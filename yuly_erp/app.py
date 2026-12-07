import hashlib
import os, sqlite3, csv, io, re, secrets, hmac
from datetime import timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from datetime import date, datetime
from functools import wraps
from flask import Flask, request, redirect, url_for, render_template_string, flash, session, send_file, abort
from werkzeug.security import generate_password_hash, check_password_hash

app=Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY')
if not app.secret_key or len(app.secret_key) < 32:
 raise RuntimeError('Configure SECRET_KEY com pelo menos 32 caracteres aleatórios.')
app.config.update(
 SESSION_COOKIE_HTTPONLY=True,
 SESSION_COOKIE_SAMESITE='Lax',
 SESSION_COOKIE_SECURE=os.environ.get('ERP_COOKIE_SECURE', '1') == '1',
 PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
 MAX_CONTENT_LENGTH=32 * 1024 * 1024,
)
DEMO_MODE = os.environ.get('ERP_DEMO', '1') == '1'
if not DEMO_MODE:
 raise RuntimeError('Este pacote foi preparado exclusivamente para demonstração.')
DB=os.environ.get('ERP_DB',os.path.join(os.path.dirname(__file__),'erp.sqlite3'))

def db():
 c=sqlite3.connect(DB, timeout=30);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');return c

DEFAULT_COMMISSION_PERCENT = 50

def cents(value):
 try:
  amount = Decimal(str(value).replace(',', '.'))
  if not amount.is_finite() or abs(amount) > Decimal('1000000000'):
   raise ValueError('Valor fora do limite permitido')
  return int((amount * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
 except (InvalidOperation, ValueError, OverflowError):
  raise ValueError('Valor monetário inválido')
def fmt(n):return f'R$ {n/100:,.2f}'.replace(',','X').replace('.',',').replace('X','.')
app.jinja_env.filters['brl']=fmt

def init():
 with db() as c:
  c.executescript('''
 CREATE TABLE IF NOT EXISTS login_attempts(client TEXT NOT NULL, attempted_at INTEGER NOT NULL);
 CREATE INDEX IF NOT EXISTS login_client_time ON login_attempts(client,attempted_at);
 CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,username TEXT UNIQUE NOT NULL,password_hash TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS suppliers(id INTEGER PRIMARY KEY,name TEXT UNIQUE NOT NULL,rate_bp INTEGER NOT NULL,extra_cents INTEGER NOT NULL DEFAULT 0);
 CREATE TABLE IF NOT EXISTS customers(id INTEGER PRIMARY KEY,name TEXT NOT NULL,phone TEXT);
 CREATE TABLE IF NOT EXISTS locations(id INTEGER PRIMARY KEY,name TEXT UNIQUE NOT NULL);
 CREATE TABLE IF NOT EXISTS pieces(id INTEGER PRIMARY KEY,code TEXT UNIQUE NOT NULL,description TEXT NOT NULL,supplier_id INTEGER REFERENCES suppliers(id),location_id INTEGER REFERENCES locations(id),list_price INTEGER NOT NULL DEFAULT 0,status TEXT NOT NULL DEFAULT 'disponivel',source_note TEXT, CHECK(status IN ('disponivel','reservada','vendida','devolvida','perdida','danificada')));
 CREATE TABLE IF NOT EXISTS deleted_sales(id INTEGER PRIMARY KEY);
 CREATE TABLE IF NOT EXISTS sales(id INTEGER PRIMARY KEY,customer_id INTEGER REFERENCES customers(id),sale_date TEXT NOT NULL,discount_cents INTEGER NOT NULL DEFAULT 0,total_cents INTEGER NOT NULL,received_cents INTEGER NOT NULL DEFAULT 0,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
 CREATE TABLE IF NOT EXISTS sale_items(id INTEGER PRIMARY KEY,sale_id INTEGER NOT NULL REFERENCES sales(id),piece_id INTEGER NOT NULL UNIQUE REFERENCES pieces(id),gross_cents INTEGER NOT NULL,discount_cents INTEGER NOT NULL,net_cents INTEGER NOT NULL,supplier_rate_bp INTEGER NOT NULL,supplier_extra_cents INTEGER NOT NULL,supplier_due_cents INTEGER NOT NULL,store_share_cents INTEGER NOT NULL);
 CREATE TABLE IF NOT EXISTS product_photos(id INTEGER PRIMARY KEY,piece_id INTEGER NOT NULL REFERENCES pieces(id),image BLOB NOT NULL);
 CREATE INDEX IF NOT EXISTS photos_by_piece ON product_photos(piece_id);
 CREATE TABLE IF NOT EXISTS installments(id INTEGER PRIMARY KEY,sale_id INTEGER NOT NULL REFERENCES sales(id),due_date TEXT NOT NULL,remaining INTEGER NOT NULL CHECK(remaining>=0));
 CREATE TABLE IF NOT EXISTS receipts(id INTEGER PRIMARY KEY,sale_id INTEGER NOT NULL REFERENCES sales(id),amount_cents INTEGER NOT NULL,received_at TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS payouts(id INTEGER PRIMARY KEY,sale_item_id INTEGER NOT NULL REFERENCES sale_items(id),amount_cents INTEGER NOT NULL,paid_at TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS expenses(id INTEGER PRIMARY KEY,description TEXT NOT NULL,amount_cents INTEGER NOT NULL,spent_at TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS stock_movements(id INTEGER PRIMARY KEY,piece_id INTEGER NOT NULL REFERENCES pieces(id),event TEXT NOT NULL,location_id INTEGER REFERENCES locations(id),created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,details TEXT);
 CREATE TABLE IF NOT EXISTS staging(id INTEGER PRIMARY KEY,source_row INTEGER,raw_data TEXT,description TEXT,code TEXT,customer TEXT,issue TEXT,status TEXT NOT NULL DEFAULT 'pendente');
 ''')
  if 'birthday' not in {row['name'] for row in c.execute('PRAGMA table_info(customers)')}:
   c.execute('ALTER TABLE customers ADD COLUMN birthday TEXT')
  if 'cash_group' not in {r['name'] for r in c.execute('PRAGMA table_info(expenses)')}:
   c.execute('ALTER TABLE expenses ADD COLUMN cash_group TEXT')
  for table,column,spec in [
   ('customers','excluded_at','INTEGER'),
   ('customers','cpf','TEXT'),
   ('customers','address','TEXT'),
   ('customers','notes',"TEXT NOT NULL DEFAULT ''"),
   ('pieces','repasse_base',"TEXT NOT NULL DEFAULT 'venda'"),
   ('sale_items','repasse_base',"TEXT NOT NULL DEFAULT 'venda'"),
   ('sale_items','base_cents','INTEGER')
  ]:
   if column not in {row['name'] for row in c.execute(f'PRAGMA table_info({table})')}:
    c.execute(f'ALTER TABLE {table} ADD COLUMN {column} {spec}')
  if 'category' not in {r['name'] for r in c.execute('PRAGMA table_info(expenses)')}:
   c.execute("ALTER TABLE expenses ADD COLUMN category TEXT NOT NULL DEFAULT 'pendente'")
  for column in ('purchase','commission_bp','excluded_at'):
   if column not in {r['name'] for r in c.execute('PRAGMA table_info(pieces)')}:
    c.execute(f'ALTER TABLE pieces ADD COLUMN {column} INTEGER')
  c.execute('CREATE TABLE IF NOT EXISTS monthly_goals(month TEXT PRIMARY KEY, target INTEGER NOT NULL)')
  if 'target_blank' not in {r['name'] for r in c.execute('PRAGMA table_info(monthly_goals)')}:
   c.execute('ALTER TABLE monthly_goals ADD COLUMN target_blank INTEGER NOT NULL DEFAULT 0')
  if 'units' not in {r['name'] for r in c.execute('PRAGMA table_info(monthly_goals)')}:
   c.execute('ALTER TABLE monthly_goals ADD COLUMN units INTEGER')
  for old,name,rate,extra in [
   ('Consignante A (fictícia)','MariahSá',5500,0),
   ('Consignante B (fictícia)','Nivania',3000,3000),
   ('Consignante C (fictícia)','Graça',3000,0),
  ]:
   c.execute('UPDATE OR IGNORE suppliers SET name=? WHERE name=?',(name,old))
   c.execute('INSERT OR IGNORE INTO suppliers(name,rate_bp,extra_cents) VALUES (?,?,?)',(name,rate,extra))
  c.execute("INSERT OR IGNORE INTO suppliers(name,rate_bp,extra_cents) VALUES ('YuBolsas',0,0)")
  c.execute("INSERT OR IGNORE INTO locations(name) VALUES ('Loja principal')")
  user=os.environ.get('ERP_ADMIN_USER','admin');pwd=os.environ.get('ERP_ADMIN_PASSWORD')
  if not pwd or len(pwd) < 12:raise RuntimeError('Configure ERP_ADMIN_PASSWORD com pelo menos 12 caracteres.')
  row=c.execute('SELECT id FROM users LIMIT 1').fetchone()
  if row:
   c.execute('UPDATE users SET username=?,password_hash=? WHERE id=?',(user,generate_password_hash(pwd),row['id']))
  else:
   c.execute('INSERT INTO users(username,password_hash) VALUES (?,?)',(user,generate_password_hash(pwd)))

def auth(f):
 @wraps(f)
 def wrapped(*a,**kw):
  if not session.get('uid'):return redirect(url_for('login'))
  return f(*a,**kw)
 return wrapped

BASE='''<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Yuly Rios | ERP</title><style>
:root{
 --font-body:"Aptos","Aptos (Corpo)","Segoe UI",Arial,sans-serif;
 --bg:rgb(255,248,241);--ink:rgb(55,32,20);--muted:rgb(112,78,57);
 --line:rgb(226,201,180);--accent:rgb(162,63,8);--orange:rgb(230,112,26);
 --deep:rgb(124,46,9);--tint:rgb(255,231,207);--surface:rgb(255,255,255);
}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px var(--font-body)}header{background:#fff;border-bottom:1px solid var(--line);padding:18px 5%;display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}header strong{font:26px var(--font-body)}small{color:var(--muted)}nav{display:flex;gap:12px;flex-wrap:wrap}a{color:var(--accent);text-decoration:none}main{max-width:1150px;margin:28px auto;padding:0 18px}h1{font:32px var(--font-body);font-weight:400}h2{font:24px var(--font-body);font-weight:400}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,190px),1fr));gap:14px}.card{background:white;border:1px solid var(--line);border-radius:12px;padding:20px;margin:14px 0}.kpi{font-size:27px;font-weight:600}label{display:block;margin:12px 0 5px;color:var(--muted)}input,select{font:inherit;min-height:44px;width:100%;padding:10px;border:1px solid rgb(166,128,99);border-radius:6px;background:white}button{font:inherit;min-height:44px;border:0;background:var(--ink);color:white;padding:11px 17px;border-radius:6px;cursor:pointer;margin-top:12px}table{width:100%;border-collapse:collapse;background:white}td,th{border-bottom:1px solid var(--line);padding:10px;text-align:left}th{color:var(--muted);font-size:13px} .scroll{overflow:auto}.alert{background:var(--tint);padding:12px;border-radius:6px;margin:8px 0}.split{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,260px),1fr));gap:18px}.hint{color:var(--muted);font-size:13px}</style><link rel="stylesheet" href="/static/layout.css?v=214"></head><body>{% if session.get('uid') %}<header class="side"><a class="brand" href="/"><img src="/static/Logo2.jpeg" alt="Yuly Rios Acessórios Finos"></a><button type="button" class="nav-toggle" aria-expanded="false" aria-controls="principal">Menu principal</button><script src="/static/nav.js" defer></script><nav id="principal">{% for path,label in links %}<a href="{{path}}" {% if request.path==path %}aria-current="page"{% endif %}>{{label}}</a>{% endfor %}<form method="post" action="/logout"><button>Sair</button></form></nav></header>{% endif %}<main>{% if session.get('uid') %}<section class="goal"><small>{{month_label}} · Demonstração</small><br><strong>Painel de metas do mês</strong><p>Vendas líquidas <b>{{actual|brl}}</b>{% if target %} de {{target|brl}} · {{((100*actual/target)|round(1))|string|replace('.',',')}}% alcançado{% endif %}</p>{% if target %}<progress max="{{target}}" value="{{actual}}" aria-label="Meta de vendas"></progress>{% elif target==0 %}<a href="/goals">Meta de vendas: R$ 0,00</a>{% else %}<a href="/goals">Definir meta mensal</a>{% endif %}
<div class="goal-stats">{% for label,value in [('Peças vendidas',metrics.pieces),('Custo de compra das peças vendidas',metrics.cost|brl),('Gastos fixos',metrics.fixed|brl),('Ticket médio',metrics.ticket|brl),('Falta em vendas',metrics.gap|brl if target is not none else 'Meta a definir'),('Faltam em peças',metrics.unit_gap if metrics.units is not none else 'Meta a definir'),('Total a receber (todos os períodos)',metrics.receivable|brl)] %}<div><small>{{label}}</small><b>{{value}}</b></div>{% endfor %}</div>
{% if metrics.missing %}<small>Custo parcial: {{metrics.missing}} peça(s) vendida(s) sem preço de compra cadastrado.</small>{% endif %}</section>{% endif %}{% with msgs=get_flashed_messages() %}{% for m in msgs %}<div class="alert">{{m}}</div>{% endfor %}{% endwith %}{{body|safe}}</main></body></html>'''
def page(body, **ctx):
 token = session.setdefault('csrf', secrets.token_urlsafe(32))
 month=date.today().strftime('%Y-%m')
 target=actual=0
 metrics={}
 if session.get('uid'):
  with db() as c:
   goal=c.execute('SELECT target,units,target_blank FROM monthly_goals WHERE month=?',(month,)).fetchone()
   target=goal['target'] if goal and not goal['target_blank'] else None
   units=goal['units'] if goal else None
   summary=c.execute("""SELECT count(i.id) pieces,count(distinct v.id) sales,
    coalesce(sum(i.net_cents),0) net,coalesce(sum(p.purchase),0) cost,count(i.id)-count(p.purchase) missing
    FROM sale_items i JOIN sales v ON v.id=i.sale_id JOIN pieces p ON p.id=i.piece_id
    WHERE substr(v.sale_date,1,7)=?""",(month,)).fetchone()
   actual=summary['net']
   fixed=c.execute("SELECT coalesce(sum(amount_cents),0) FROM expenses WHERE category='fixo' AND substr(spent_at,1,7)=?",(month,)).fetchone()[0]
   receivable=c.execute("SELECT coalesce(sum(total_cents-received_cents),0) FROM sales WHERE received_cents<total_cents").fetchone()[0]
   metrics=dict(pieces=summary['pieces'],cost=summary['cost'],missing=summary['missing'],fixed=fixed,
                ticket=(actual+summary['sales']//2)//summary['sales'] if summary['sales'] else 0,
                gap=max(0,(target or 0)-actual),units=units,unit_gap=max(0,(units or 0)-summary['pieces']),
                receivable=receivable)
 links=[('/','Início'),('/sales','Registrar venda'),('/customers','Cadastro de clientes'),('/pieces','Cadastro de produtos'),('/cash','Fluxo de caixa'),('/finance','DRE'),('/indicators','Painel de indicadores'),('/goals','Cadastro de metas do mês'),('/sales-panel','Painel de vendas'),('/reports','Relatórios'),('/backup','Backup')]
 html = render_template_string(BASE, body=render_template_string(body, **ctx),metrics=metrics,links=links,actual=actual,target=target,month_label=date.today().strftime('%m/%Y'))
 html = re.sub(r'(<form\b[^>]*method="post"[^>]*>)',
               lambda match: match[0] + '<input type="hidden" name="csrf_token" value="' + token + '">', html)
 return html

@app.before_request
def protect_forms():
 if request.method == 'POST':
  expected = session.get('csrf', '')
  supplied = request.form.get('csrf_token', '')
  if not expected or not hmac.compare_digest(expected, supplied):
   abort(400, 'Formulário expirado. Atualize a página e tente novamente.')

@app.after_request
def response_headers(response):
 response.headers['Cache-Control'] = 'no-store'
 response.headers['X-Content-Type-Options'] = 'nosniff'
 response.headers['X-Frame-Options'] = 'DENY'
 response.headers['Referrer-Policy'] = 'same-origin'
 response.headers['Content-Security-Policy'] = "default-src 'self'; style-src 'self' 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'self'"
 return response

@app.route('/healthz')
def healthz():
 with db() as connection:
  connection.execute('SELECT 1').fetchone()
 return {'status': 'ok'}

@app.route('/backup')
@auth
def backup():
 output = io.BytesIO()
 with db() as source:
  with sqlite3.connect(':memory:') as snapshot:
   source.backup(snapshot)
   # Exclude authentication secrets from the downloadable business backup.
   snapshot.execute('DELETE FROM users')
   snapshot.execute('DELETE FROM login_attempts')
   snapshot.commit()
   snapshot.execute('VACUUM')
   output.write(snapshot.serialize())
 output.seek(0)
 return send_file(output, as_attachment=True, download_name='yuly-demo-backup.sqlite3', mimetype='application/octet-stream')

@app.route('/login',methods=['GET','POST'])
def login():
 if request.method=='POST':
  with db() as c:
   client = request.remote_addr or 'unknown'
   c.execute('BEGIN IMMEDIATE')
   c.execute("DELETE FROM login_attempts WHERE attempted_at < CAST(strftime('%s','now') AS INTEGER)-900")
   attempts=c.execute('SELECT COUNT(*) FROM login_attempts WHERE client=?',(client,)).fetchone()[0]
   if attempts>=10:
    return ('Muitas tentativas. Aguarde 15 minutos.',429)
   c.execute("INSERT INTO login_attempts VALUES (?,CAST(strftime('%s','now') AS INTEGER))",(client,))
   u=c.execute('SELECT * FROM users WHERE username=?',(request.form.get('username',''),)).fetchone()
  if u and check_password_hash(u['password_hash'],request.form['password']):session.clear();session['uid']=u['id'];session.permanent=True;return redirect('/')
  flash('Credenciais inválidas')
 return page('''<div class="card" style="max-width:440px;margin:50px auto"><h1>Acesso administrativo</h1><form method="post"><label>Usuário</label><input name="username" required><label>Senha</label><input name="password" type="password" required><button>Entrar</button></form><p class="hint">Defina ERP_ADMIN_PASSWORD antes da primeira execução.</p></div>''')
@app.route('/logout',methods=['POST'])
def logout():session.clear();return redirect('/login')

@app.route('/')
@auth
def dashboard():
 return page("""<h1>Início</h1><div class="grid">
 {% for title,actions in [('Operações da loja',[('/sales','Registrar venda'),('/customers','Cadastrar cliente'),('/pieces','Cadastrar produto')]),('Recebimentos',[('/reports?action=receber&start=&end=','Receber de clientes'),('/reports?action=cobrar&start=&end=','Cobrar parcelas vencidas')]),('Consultas e pagamentos',[('/reports','Relatório de vendas'),('/reports/nivania','Repasses da Nivania'),('/cash','Consultar fluxo de caixa')])] %}
 <section class="card"><h2>{{title}}</h2>{% for href,label in actions %}<p><a href="{{href}}">{{label}}</a></p>{% endfor %}</section>{% endfor %}</div>""")

@app.route('/goals',methods=['GET','POST'])
@auth
def goals():
 current=date.today().strftime('%Y-%m')
 year=request.args.get('year',current[:4])
 if not re.fullmatch(r'[1-9][0-9]{3}',year):abort(400,'Ano inválido')
 selected=request.args.get('month',year+current[4:])
 def valid_month(value):
  return bool(re.fullmatch(year+r'-(0[1-9]|1[0-2])',value))
 if not valid_month(selected):abort(400,'Mês inválido')
 with db() as c:
  if request.method=='POST':
   try:
    selected=request.form.get('month',selected)
    if not valid_month(selected):raise ValueError('Selecione um mês do ano consultado.')
    raw_target=request.form.get('target','').strip()
    target=cents(raw_target or '0')
    units=request.form.get('units','').strip()
    if target<0 or (units and not re.fullmatch(r'[0-9]{1,9}',units)):
     raise ValueError('Use zero, um valor positivo ou deixe em branco.')
    c.execute('INSERT INTO monthly_goals(month,target,units,target_blank) VALUES (?,?,?,?) ON CONFLICT(month) DO UPDATE SET target=excluded.target, units=excluded.units,target_blank=excluded.target_blank',(selected,target,int(units) if units else None,not raw_target))
    flash('Metas do mês salvas.')
    return redirect(url_for('goals',year=year,month=selected))
   except ValueError as error:flash(str(error))
  goals_by_month={r['month']:dict(r) for r in c.execute('SELECT * FROM monthly_goals WHERE substr(month,1,4)=?',(year,))}
  sales=monthly_sales(c,year)
 return page(app.jinja_loader.get_source(app.jinja_env,'goals.html')[0],year=year,selected=selected,months=MONTHS,
             goals=goals_by_month,sales=sales,editing=goals_by_month.get(selected,{}))

def customer_fields():
 name=request.form.get('name','').strip()
 if not name:raise ValueError('Informe o nome da cliente.')
 birthday=request.form.get('birthday','').strip()
 if birthday:
  try:birthday=date.fromisoformat(birthday).isoformat()
  except ValueError:raise ValueError('Informe uma data de aniversário válida.')
 return name,request.form.get('phone','').strip(),birthday or None,request.form.get('notes','').strip(),request.form.get('cpf','').strip(),request.form.get('address','').strip()

@app.route('/customers',methods=['GET','POST'])
@auth
def customers():
 with db() as c:
  if request.method=='POST':
   try:
    c.execute('INSERT INTO customers(name,phone,birthday,notes,cpf,address) VALUES (?,?,?,?,?,?)',customer_fields())
    return redirect('/customers')
   except ValueError as error:flash(str(error))
  rows=c.execute("""
   SELECT c.*,coalesce(sum(i.net_cents),0) total,count(i.id) pieces, (SELECT coalesce(sum(x.total_cents-x.received_cents),0) FROM sales x WHERE x.customer_id=c.id) balance
   FROM customers c LEFT JOIN sales v ON v.customer_id=c.id
   LEFT JOIN sale_items i ON i.sale_id=v.id WHERE c.excluded_at IS NULL GROUP BY c.id ORDER BY c.name COLLATE NOCASE,c.id
  """).fetchall()
 return page(app.jinja_loader.get_source(app.jinja_env,'customers.html')[0],rows=rows)

@app.post('/customers/<int:customer_id>/exclude')
@auth
def exclude_customer(customer_id):
 with db() as c:
  c.execute('UPDATE customers SET excluded_at=unixepoch() WHERE id=? AND excluded_at IS NULL',(customer_id,))
 flash('Cliente removido do cadastro ativo.')
 return redirect('/customers')

@app.route('/customers/<int:customer_id>',methods=['GET','POST'])
@auth
def customer_history(customer_id):
 with db() as c:
  customer=c.execute('SELECT * FROM customers WHERE id=?',(customer_id,)).fetchone()
  if customer is None:abort(404)
  if request.method=='POST':
   try:
    c.execute('UPDATE customers SET name=?,phone=?,birthday=?,notes=?,cpf=?,address=? WHERE id=?',(*customer_fields(),customer_id))
    flash('Cadastro atualizado.')
    return redirect(url_for('customer_history',customer_id=customer_id))
   except ValueError as error:flash(str(error))
  items=c.execute("""
   SELECT v.id sale_id,v.sale_date,p.code,p.description,p.status,i.gross_cents,i.discount_cents,i.net_cents
   FROM sales v JOIN sale_items i ON i.sale_id=v.id JOIN pieces p ON p.id=i.piece_id
   WHERE v.customer_id=? ORDER BY v.sale_date DESC,v.id DESC,i.id
  """,(customer_id,)).fetchall()
  sales=c.execute("SELECT id,total_cents,received_cents FROM sales WHERE customer_id=? ORDER BY sale_date,id",(customer_id,)).fetchall()
  schedule=c.execute("""SELECT i.*,v.id sale FROM installments i JOIN sales v ON v.id=i.sale_id
   WHERE v.customer_id=? AND i.remaining>0 ORDER BY i.due_date,i.id""",(customer_id,)).fetchall()
  receipts=c.execute("""SELECT r.* FROM receipts r JOIN sales v ON v.id=r.sale_id
   WHERE v.customer_id=? ORDER BY r.received_at DESC,r.id DESC""",(customer_id,)).fetchall()
 total=sum(r['total_cents'] for r in sales)
 paid=sum(r['received_cents'] for r in sales)
 return page(app.jinja_loader.get_source(app.jinja_env,'customer_history.html')[0],
             customer=customer,items=items,total=total,paid=paid,balance=total-paid,
             open_sales=[r for r in sales if r['received_cents']<r['total_cents']],
             schedule=schedule,receipts=receipts,today=date.today().isoformat(),
             unscheduled=total-paid-sum(r['remaining'] for r in schedule))

@app.route('/customers/<int:customer_id>/schedule',methods=['POST'])
@auth
def schedule_payment(customer_id):
 with db() as c:
  try:
   c.execute('BEGIN IMMEDIATE')
   sale=c.execute('SELECT * FROM sales WHERE id=? AND customer_id=?',(request.form['sale_id'],customer_id)).fetchone()
   if not sale:raise ValueError('Selecione uma venda desta cliente.')
   booked=c.execute('SELECT coalesce(sum(remaining),0) FROM installments WHERE sale_id=?',(sale['id'],)).fetchone()[0]
   amount=cents(request.form['amount'])
   due=date.fromisoformat(request.form['due_date']).isoformat()
   if amount<=0 or amount>sale['total_cents']-sale['received_cents']-booked:
    raise ValueError('O valor deve caber no saldo ainda sem vencimento desta venda.')
   c.execute('INSERT INTO installments(sale_id,due_date,remaining) VALUES (?,?,?)',(sale['id'],due,amount))
   flash('Vencimento registrado.')
  except ValueError as error:
   c.rollback()
   flash(str(error))
 return redirect(url_for('customer_history',customer_id=customer_id))

CASH_GROUPS=('Aluguel','Marketing','Vouchers','Custo com evento','Combustível','Frete','Outras despesas')

@app.route('/cash',methods=['GET','POST'])
@auth
def cash():
 today=date.today()
 year=request.args.get('year',str(today.year))
 if not re.fullmatch(r'[1-9][0-9]{3}',year):abort(400,'Ano inválido')
 month=request.args.get('month',today.month,type=int)
 if not 1<=month<=12:abort(400,'Mês inválido')
 group=request.args.get('group',CASH_GROUPS[0])
 if request.method=='POST':
  try:
   group=request.form['group']
   kind=request.form['category']
   amount=cents(request.form['amount'])
   spent=date.fromisoformat(request.form['spent_at'])
   if group not in CASH_GROUPS or kind not in ('fixo','variavel') or amount<=0:
    raise ValueError('Confira o grupo, a classificação e o valor.')
   with db() as c:
    c.execute('INSERT INTO expenses(description,amount_cents,spent_at,category,cash_group) VALUES (?,?,?,?,?)',
              (request.form.get('description','').strip() or group,amount,spent.isoformat(),kind,group))
   flash('Despesa registrada no fluxo de caixa e na DRE.')
   return redirect(url_for('cash',year=spent.year,month=spent.month,group=group))
  except ValueError as error:flash(str(error))
 movements="""SELECT received_at day,'Recebimentos' label,amount_cents amount FROM receipts
  UNION ALL SELECT paid_at,'Repasses',-amount_cents FROM payouts
  UNION ALL SELECT spent_at,coalesce(cash_group,'Outras despesas'),-amount_cents FROM expenses"""
 with db() as c:
  opening=c.execute('SELECT coalesce(sum(amount),0) FROM ('+movements+') WHERE day<?',(year+'-01-01',)).fetchone()[0]
  totals=c.execute('SELECT substr(day,6,2) month,label,sum(amount) amount FROM ('+movements+
   ') WHERE day BETWEEN ? AND ? GROUP BY month,label',(year+'-01-01',year+'-12-31')).fetchall()
  pending=c.execute("""SELECT i.due_date,i.remaining,c.name,c.id customer_id,v.id sale_id
   FROM installments i JOIN sales v ON v.id=i.sale_id JOIN customers c ON c.id=v.customer_id
   WHERE i.remaining>0 AND substr(i.due_date,1,4)=? ORDER BY i.due_date,c.name,i.id""",(year,)).fetchall()
  forecast=[0]*12
  for row in pending:forecast[int(row['due_date'][5:7])-1]+=row['remaining']
  details=c.execute("""SELECT received_at day,'Recebimentos' label,'Venda #'||sale_id description,amount_cents amount FROM receipts WHERE substr(received_at,1,4)=?
   UNION ALL SELECT paid_at,'Repasses','Item de venda #'||sale_item_id,-amount_cents FROM payouts WHERE substr(paid_at,1,4)=?
   UNION ALL SELECT spent_at,coalesce(cash_group,'Outras despesas'),description,-amount_cents FROM expenses WHERE substr(spent_at,1,4)=?
   ORDER BY day DESC""",(year,year,year)).fetchall()
 matrix={label:[0]*12 for label in ('Recebimentos','Repasses',*CASH_GROUPS)}
 for row in totals:matrix[row['label']][int(row['month'])-1]=row['amount']
 net=[sum(values) for values in zip(*matrix.values())]
 balances=[]
 balance=opening
 for change in net:
  balance+=change
  balances.append(balance)
 default_day=today.isoformat() if int(year)==today.year and month==today.month else f'{year}-{month:02}-01'
 return page(app.jinja_loader.get_source(app.jinja_env,'cash.html')[0],matrix=matrix,groups=CASH_GROUPS,selected=group,
             year=year,months=MONTHS,net=net,balances=balances,opening=opening,default_day=default_day,details=details,pending=pending,forecast=forecast)

@app.route('/indicators')
@auth
def indicators():
 year=request.args.get('year','')
 month=request.args.get('month',date.today().strftime('%Y-%m'))
 if year:
  if not re.fullmatch(r'[1-9][0-9]{3}',year):abort(400,'Ano inválido')
  start,end=year+'-01-01',year+'-12-31'
  period_label='Ano '+year
 else:
  if not re.fullmatch(r'[1-9][0-9]{3}-(0[1-9]|1[0-2])',month):abort(400,'Mês inválido')
  start,end=month+'-01',month+'-31'
  period_label=month[5:]+'/'+month[:4]
 with db() as c:
  rows=c.execute("""
   SELECT c.id,c.name,count(v.id) sales,sum(v.total_cents) total,
    sum((SELECT count(*) FROM sale_items i WHERE i.sale_id=v.id)) pieces
   FROM customers c JOIN sales v ON c.id=v.customer_id
   WHERE v.sale_date BETWEEN ? AND ? GROUP BY c.id ORDER BY total DESC,c.name,c.id
  """,(start,end)).fetchall()
 total=sum(r['total'] for r in rows)
 sales=sum(r['sales'] for r in rows)
 return page(app.jinja_loader.get_source(app.jinja_env,'indicators.html')[0],month=month,year=year,
             period_label=period_label,years=(2027,2028,2029),rows=rows,total=total,
             sales=sales,pieces=sum(r['pieces'] for r in rows),ticket=(total+sales//2)//sales if sales else 0)

def read_photos():
 from PIL import Image, ImageOps, UnidentifiedImageError
 from pillow_heif import register_heif_opener
 register_heif_opener()
 photos=[]
 files=[f for field in ('camera','gallery') for f in request.files.getlist(field) if f.filename]
 if len(files)>5:raise ValueError('Escolha até cinco fotos por envio.')
 for file in files:
  try:
   with Image.open(file.stream) as im:
    if im.format not in ('JPEG','PNG','HEIF','WEBP') or im.width*im.height>52000000:
     raise ValueError('Use JPEG, PNG, HEIC ou WebP de até 52 megapixels.')
    im.thumbnail((1600,1600))
    photo=ImageOps.exif_transpose(im).convert('RGB')
    out=io.BytesIO()
    photo.save(out,'JPEG',quality=84)
    photos.append(out.getvalue())
  except (UnidentifiedImageError,OSError,Image.DecompressionBombError):
   raise ValueError('Foto inválida ou grande demais.')
 return photos

def save_photos(c,piece_id,photos):
 c.executemany('INSERT INTO product_photos(piece_id,image) VALUES (?,?)',[(piece_id,photo) for photo in photos])

@app.get('/photos/<int:photo_id>')
@auth
def show_photo(photo_id):
 with db() as c:
  row=c.execute('SELECT image FROM product_photos WHERE id=?',(photo_id,)).fetchone()
 if row is None:abort(404)
 return send_file(io.BytesIO(row['image']),mimetype='image/jpeg')

@app.post('/pieces/<int:piece_id>/photos')
@auth
def add_photos(piece_id):
 try:
  photos=read_photos()
  if not photos:raise ValueError('Escolha uma foto.')
  with db() as c:
   if not c.execute('SELECT 1 FROM pieces WHERE id=? AND excluded_at IS NULL',(piece_id,)).fetchone():abort(404)
   save_photos(c,piece_id,photos)
  flash('Fotos salvas.')
 except ValueError as e:flash(str(e))
 return redirect('/pieces')

@app.errorhandler(413)
def large_upload(error):
 return page('<h1>Envio grande demais</h1><p>Envie menos fotos por vez. O limite por envio é 32 MB.</p><a href="/pieces">Voltar ao cadastro</a>'),413

@app.route('/pieces',methods=['GET','POST'])
@auth
def pieces():
 with db() as c:
  if request.method=='POST':
   try:
    code=request.form['code'].strip();description=request.form['description'].strip()
    if not code or not description:raise ValueError('Código e descrição são obrigatórios')
    price=cents(request.form['price'])
    if price<0:raise ValueError('Preço inválido')
    purchase=cents(request.form['purchase']) if 'purchase' in request.form else None
    rate=cents(request.form.get('rate', DEFAULT_COMMISSION_PERCENT))
    if (purchase is not None and purchase<0) or not 0<=rate<=10000:raise ValueError('Confira compra e comissão.')
    loc=int(request.form['location']);sup=int(request.form['supplier'])
    supplier=c.execute('SELECT name FROM suppliers WHERE id=?',(sup,)).fetchone()
    basis=request.form.get('repasse_base','venda')
    mode=request.form.get('nivania_mode')
    if mode is not None:
     if not supplier or supplier['name']!='Nivania' or mode not in ('compra_percentual','venda'):
      raise ValueError('Regra de repasse inválida.')
     if mode=='compra_percentual' and not request.form.get('nivania_rate'):
      raise ValueError('Informe o percentual sobre a compra.')
     basis=mode
    if supplier and supplier['name']=='Nivania' and mode!='venda' and 'nivania_rate' in request.form:
     basis='compra_percentual'
     rate=cents(request.form['nivania_rate'])
     if purchase is None or not 0<=rate<=10000:raise ValueError('Confira o preço de compra e o percentual da Nivania.')
    elif basis not in ('compra','venda') or (basis=='compra' and (not supplier or supplier['name']!='Nivania' or purchase is None)):
     raise ValueError('Base de repasse inválida.')
    photos=read_photos()
    cur=c.execute('INSERT INTO pieces(code,description,supplier_id,location_id,list_price,purchase,commission_bp,repasse_base) VALUES (?,?,?,?,?,?,?,?)',(code,description,sup,loc,price,purchase,rate,basis))
    save_photos(c,cur.lastrowid,photos)
    c.execute('INSERT INTO stock_movements(piece_id,event,location_id) VALUES (?,?,?)',(cur.lastrowid,'entrada',loc));c.commit();flash('Produto cadastrado');return redirect('/pieces')
   except (ValueError,sqlite3.IntegrityError,AssertionError) as e:c.rollback();flash('Erro no cadastro: '+str(e))
  selected=request.args.get('supplier',type=int)
  summary=c.execute("""SELECT count(*) quantity,coalesce(sum(purchase),0) purchase,
   coalesce(sum(list_price),0) sale,count(*)-count(purchase) missing
   FROM pieces WHERE excluded_at IS NULL AND status IN ('disponivel','reservada')
   AND (? IS NULL OR supplier_id=?)""",(selected,selected)).fetchone()
  items=c.execute('SELECT p.*,(SELECT group_concat(id) FROM product_photos WHERE piece_id=p.id) photo_ids,coalesce(p.commission_bp,s.rate_bp) effective_rate,s.name supplier,l.name location,buyer.id buyer_id,buyer.name buyer_name FROM pieces p LEFT JOIN suppliers s ON s.id=p.supplier_id LEFT JOIN locations l ON l.id=p.location_id LEFT JOIN sale_items si ON si.piece_id=p.id LEFT JOIN sales v ON v.id=si.sale_id LEFT JOIN customers buyer ON buyer.id=v.customer_id WHERE p.excluded_at IS NULL AND (? IS NULL OR p.supplier_id=?) ORDER BY p.id DESC',(selected,selected)).fetchall()
  sups=c.execute('SELECT * FROM suppliers').fetchall();locs=c.execute('SELECT * FROM locations').fetchall()
 return page(app.jinja_loader.get_source(app.jinja_env,'products.html')[0],items=items,sups=sups,locs=locs,summary=summary,selected=selected,default_rate=DEFAULT_COMMISSION_PERCENT)

@app.route('/pieces/<int:piece_id>/exclude',methods=['POST'])
@auth
def exclude_piece(piece_id):
 with db() as c:
  changed=c.execute("UPDATE pieces SET excluded_at=unixepoch() WHERE id=? AND excluded_at IS NULL",(piece_id,))
  if changed.rowcount:
   c.execute("INSERT INTO stock_movements(piece_id,event,location_id) SELECT id,'exclusão',location_id FROM pieces WHERE id=?",(piece_id,))
   flash('Peça excluída do cadastro.')
 return redirect(url_for('pieces'))

@app.route('/sales',methods=['GET','POST'])
@auth
def sales():
 with db() as c:
  if request.method=='POST':
   try:
    name=request.form.get('customer','').strip()
    selected=request.form.get('customer_id','').strip()
    if not name and not selected:raise ValueError('Informe a cliente.')
    ids=request.form.getlist('piece_id')
    prices=request.form.getlist('gross')
    discounts=request.form.getlist('discount')
    if not ids or len(ids)!=len(prices) or len(ids)!=len(discounts):raise ValueError('Confira as peças e os preços.')
    c.execute('BEGIN IMMEDIATE')
    items=[]
    for raw_id,price,rebate in zip(ids,prices,discounts):
     piece_id=int(raw_id)
     gross=cents(price)
     discount=cents(rebate)
     if gross<=0 or not 0<=discount<=gross:raise ValueError('Confira o preço e o desconto de cada peça.')
     p=c.execute('SELECT p.*,coalesce(p.commission_bp,s.rate_bp) rate_bp,s.extra_cents FROM pieces p JOIN suppliers s ON s.id=p.supplier_id WHERE p.excluded_at IS NULL AND p.id=?',(piece_id,)).fetchone()
     if not p or p['status']!='disponivel':raise ValueError('Peça indisponível')
     net=gross-discount
     basis=p['purchase'] if p['repasse_base'] in ('compra','compra_percentual') else net
     extra=0 if p['repasse_base']=='compra_percentual' else p['extra_cents']
     due=(basis*p['rate_bp']+5000)//10000+extra
     if due>net:raise ValueError('Repasse excede o valor líquido da peça '+p['code'])
     items.append((piece_id,gross,discount,net,p['rate_bp'],extra,due,net-due,p['repasse_base'],basis))
    if len({item[0] for item in items})!=len(items):raise ValueError('Cada peça pode aparecer apenas uma vez na venda.')
    total=sum(item[3] for item in items)
    discount_total=sum(item[2] for item in items)
    amounts=request.form.getlist('scheduled_amount')
    dates=request.form.getlist('due_date')
    if len(amounts)!=len(dates):raise ValueError('Confira os vencimentos.')
    installments=[]
    for due_date,value in zip(dates,amounts):
     if not due_date and not value:continue
     if not due_date or not value:raise ValueError('Informe data e valor de cada parcela.')
     day=date.fromisoformat(due_date)
     amount=cents(value)
     if day<date.today() or amount<=0:raise ValueError('Confira a data e o valor da parcela.')
     installments.append((day.isoformat(),amount))
    if sum(amount for _,amount in installments)>total:raise ValueError('Parcelas excedem o valor líquido.')
    if selected:
     record=c.execute('SELECT id FROM customers WHERE id=? AND excluded_at IS NULL',(int(selected),)).fetchone()
     if record is None:raise ValueError('Cliente não encontrado')
     customer=record['id']
    else:
     customer=c.execute('INSERT INTO customers(name) VALUES (?)',(name,)).lastrowid
    cur=c.execute('INSERT INTO sales(id,customer_id,sale_date,discount_cents,total_cents) SELECT max(coalesce((SELECT max(id) FROM sales),0),coalesce((SELECT max(id) FROM deleted_sales),0))+1,?,?,?,?',(customer,date.today().isoformat(),discount_total,total));sale=cur.lastrowid
    c.executemany('INSERT INTO installments(sale_id,due_date,remaining) VALUES (?,?,?)',[(sale,day,amount) for day,amount in installments])
    c.executemany('INSERT INTO sale_items(sale_id,piece_id,gross_cents,discount_cents,net_cents,supplier_rate_bp,supplier_extra_cents,supplier_due_cents,store_share_cents,repasse_base,base_cents) VALUES (?,?,?,?,?,?,?,?,?,?,?)',[(sale,*item) for item in items])
    for piece_id,*_ in items:
     c.execute("UPDATE pieces SET status='vendida' WHERE id=?",(piece_id,))
     c.execute("INSERT INTO stock_movements(piece_id,event,location_id,details) SELECT id,'venda',location_id,? FROM pieces WHERE id=?",(f'Venda {sale}',piece_id))
    c.commit();flash(f'Venda {sale} registrada; aguarda recebimento');return redirect(url_for('customer_history',customer_id=customer))
   except (ValueError,sqlite3.IntegrityError) as e:c.rollback();flash('Venda não concluída: '+str(e))
  clients=c.execute('SELECT id,name,phone FROM customers WHERE excluded_at IS NULL ORDER BY name COLLATE NOCASE,id').fetchall()
  avail=c.execute("SELECT p.*,s.name supplier FROM pieces p JOIN suppliers s ON s.id=p.supplier_id WHERE p.excluded_at IS NULL AND p.status='disponivel' ORDER BY p.code").fetchall()
  rows=c.execute('SELECT v.*,c.name customer FROM sales v JOIN customers c ON c.id=v.customer_id ORDER BY v.id DESC').fetchall()
 return page('''<h1>Vendas</h1><div class="card"><h2>Registrar venda</h2><form method="post"><div id="cart"><fieldset class="sale-item"><legend>Peça</legend><label>Pesquisar peça por código, descrição ou preço<input class="search-piece" type="search"></label><label>Peça disponível</label><select name="piece_id" required>{% for p in avail %}<option value="{{p.id}}" data-price="{{p.list_price}}">{{p.code}} — {{p.description}} — {{p.supplier}} ({{p.list_price|brl}})</option>{% endfor %}</select><div class="split"><label>Preço (R$)<input name="gross" required></label><label>Desconto (R$)<input name="discount" value="0" required></label></div><button type="button" class="remove-item" hidden>Remover peça</button></fieldset></div><button type="button" id="add-item">Adicionar outra peça</button><div class="split"><div><label>Cliente da venda<select name="customer_id"><option value="">Cadastrar novo cliente</option>{% for c in clients %}<option value="{{c.id}}" {% if selected==c.id %}selected{% endif %}>{{c.name}} · #{{c.id}} {{c.phone or ""}}</option>{% endfor %}</select></label><label>Nome (apenas para novo cliente)<input name="customer"></label></div></div><fieldset><legend>Próximos pagamentos</legend><div id="dates"><div class="split"><label>Vencimento<input type="date" name="due_date"></label><label>Valor previsto (R$)<input name="scheduled_amount" type="number" min=".01" step=".01"></label></div></div><button type="button" id="add-date">Adicionar parcela</button><p id="schedule-total" aria-live="polite"></p></fieldset><button>Concluir venda</button><script src="/static/sales.js" defer></script></form></div><div class="card scroll"><h2>Vendas realizadas</h2><table><tr><th>ID</th><th>Data</th><th>Cliente</th><th>Venda líquida</th><th>Recebido</th><th>Falta receber</th><th>Ação</th></tr>{% for r in rows %}<tr><td>{{r.id}}</td><td>{{r.sale_date}}</td><td>{{r.customer}}</td><td>{{r.total_cents|brl}}</td><td>{{r.received_cents|brl}}</td><td>{{(r.total_cents-r.received_cents)|brl}}</td><td><a href="/receive/{{r.id}}">Receber</a> · <a href="/sales/{{r.id}}/manage">Editar</a> · <a href="/sales/{{r.id}}/manage#excluir">Excluir</a></td></tr>{% endfor %}</table></div>''',avail=avail,rows=rows,clients=clients,selected=request.args.get('cliente',type=int))

@app.route('/sales/<int:sale_id>/manage',methods=['GET','POST'])
@auth
def manage_sale(sale_id):
 with db() as c:
  if request.method=='POST':c.execute('BEGIN IMMEDIATE')
  sale=c.execute('SELECT * FROM sales WHERE id=?',(sale_id,)).fetchone()
  if sale is None:abort(404)
  items=c.execute("""SELECT i.*,p.code,p.description,p.location_id FROM sale_items i
   JOIN pieces p ON p.id=i.piece_id WHERE i.sale_id=? ORDER BY i.id""",(sale_id,)).fetchall()
  schedule=c.execute('SELECT * FROM installments WHERE sale_id=? AND remaining>0 ORDER BY due_date,id',(sale_id,)).fetchall()
  paid=c.execute('SELECT coalesce(sum(amount_cents),0) FROM payouts WHERE sale_item_id IN (SELECT id FROM sale_items WHERE sale_id=?)',(sale_id,)).fetchone()[0]
  version=hashlib.sha256(repr((tuple(sale),[tuple(i) for i in items],[tuple(i) for i in schedule],paid)).encode()).hexdigest()
  clients=c.execute('SELECT id,name FROM customers WHERE excluded_at IS NULL OR id=? ORDER BY name,id',(sale['customer_id'],)).fetchall()
  if request.method=='POST':
   try:
    if request.form.get('version')!=version:raise ValueError('A venda mudou. Confira os dados atuais antes de confirmar.')
    if request.form.get('action')=='delete':
     c.execute('DELETE FROM payouts WHERE sale_item_id IN (SELECT id FROM sale_items WHERE sale_id=?)',(sale_id,))
     for item in items:
      c.execute("UPDATE pieces SET status='disponivel' WHERE id=? AND status='vendida'",(item['piece_id'],))
      c.execute("INSERT INTO stock_movements(piece_id,event,location_id,details) VALUES (?,'cancelamento de venda',?,?)",(item['piece_id'],item['location_id'],f'Venda {sale_id}'))
     c.execute('INSERT INTO deleted_sales(id) VALUES (?)',(sale_id,))
     for table in ('receipts','installments','sale_items'):
      c.execute(f'DELETE FROM {table} WHERE sale_id=?',(sale_id,))
     c.execute('DELETE FROM sales WHERE id=?',(sale_id,))
     flash('Venda excluída. As peças foram liberadas e os vencimentos removidos.')
    elif request.form.get('action')=='edit':
     customer=int(request.form.get('customer_id',''))
     if customer not in [r['id'] for r in clients]:raise ValueError('Cliente inválido.')
     day=date.fromisoformat(request.form.get('sale_date',''))
     first_receipt=c.execute('SELECT min(received_at) FROM receipts WHERE sale_id=?',(sale_id,)).fetchone()[0]
     if day>date.today() or (first_receipt and day.isoformat()>first_receipt):raise ValueError('Confira a data de venda e a data do primeiro recebimento.')
     total=discount_total=0
     for item in items:
      gross=cents(request.form.get(f"gross_{item['id']}"))
      discount=cents(request.form.get(f"discount_{item['id']}"))
      if gross<=0 or not 0<=discount<=gross:raise ValueError('Confira os valores da peça.')
      net=gross-discount
      base=item['base_cents'] if item['repasse_base'] in ('compra','compra_percentual') else net
      due=(base*item['supplier_rate_bp']+5000)//10000+item['supplier_extra_cents']
      if due>net:raise ValueError('O repasse excede a venda líquida.')
      if paid and (gross!=item['gross_cents'] or discount!=item['discount_cents']):raise ValueError('O valor da peça já tem repasse registrado.')
      c.execute('UPDATE sale_items SET gross_cents=?,discount_cents=?,net_cents=?,base_cents=?,supplier_due_cents=?,store_share_cents=? WHERE id=?',(gross,discount,net,base,due,net-due,item['id']))
      total+=net
      discount_total+=discount
     balance=total-sale['received_cents']
     if balance<0:raise ValueError('O total fica abaixo do valor já recebido.')
     scheduled=0
     for entry in schedule:
      amount=cents(request.form.get(f"amount_{entry['id']}"))
      due_day=date.fromisoformat(request.form.get(f"date_{entry['id']}",''))
      if amount<0 or due_day<day:raise ValueError('Confira os vencimentos e valores das parcelas.')
      scheduled+=amount
      c.execute('UPDATE installments SET remaining=?,due_date=? WHERE id=?',(amount,due_day.isoformat(),entry['id']))
     if scheduled>balance:raise ValueError('As parcelas em aberto excedem o novo saldo. Ajuste os valores.')
     c.execute('UPDATE sales SET sale_date=?,customer_id=?,discount_cents=?,total_cents=? WHERE id=?',(day.isoformat(),customer,discount_total,total,sale_id))
     flash('Venda atualizada.')
    else:raise ValueError('Ação inválida.')
    c.commit()
    return redirect('/sales')
   except ValueError as error:
    c.rollback()
    flash(str(error))
 return page(app.jinja_loader.get_source(app.jinja_env,'manage_sale.html')[0],sale=sale,items=items,schedule=schedule,clients=clients,version=version,paid=paid)

@app.route('/receive/<int:sale_id>',methods=['GET','POST'])
@auth
def receive(sale_id):
 with db() as c:
  if request.method=='POST':
   try:
    amount=cents(request.form['amount']);c.execute('BEGIN IMMEDIATE');sale=c.execute('SELECT * FROM sales WHERE id=?',(sale_id,)).fetchone()
    if not sale or amount<=0 or amount>sale['total_cents']-sale['received_cents']:raise ValueError('Recebimento inválido ou superior ao saldo')
    received=date.fromisoformat(request.form.get('received_at',date.today().isoformat()))
    if received>date.today():raise ValueError('Para pagamentos futuros, agende um vencimento.')
    if received.isoformat()<sale['sale_date']:raise ValueError('Data de recebimento anterior à venda.')
    c.execute('INSERT INTO receipts(sale_id,amount_cents,received_at) VALUES (?,?,?)',(sale_id,amount,received.isoformat()))
    available=amount
    for installment in c.execute('SELECT id,remaining FROM installments WHERE sale_id=? AND remaining>0 ORDER BY due_date,id',(sale_id,)).fetchall():
     if not available:break
     applied=min(available,installment['remaining'])
     c.execute('UPDATE installments SET remaining=remaining-? WHERE id=?',(applied,installment['id']))
     available-=applied
    c.execute('UPDATE sales SET received_cents=received_cents+? WHERE id=?',(amount,sale_id));c.commit();flash('Recebimento registrado');return redirect(url_for('customer_history',customer_id=sale['customer_id']))
   except ValueError as e:
    c.rollback();flash(str(e))
  sale=c.execute('SELECT * FROM sales WHERE id=?',(sale_id,)).fetchone()
 if not sale:return ('Venda inexistente',404)
 return page('''<h1>Recebimento da venda {{sale.id}}</h1><div class="card"><p>Total: {{sale.total_cents|brl}} · Recebido: {{sale.received_cents|brl}}</p><form method="post"><label>Valor recebido (R$)</label><input name="amount" required><button>Registrar recebimento</button></form></div>''',sale=sale)

MONTHS = ('Janeiro','Fevereiro','Março','Abril','Maio','Junho','Julho','Agosto','Setembro','Outubro','Novembro','Dezembro')

def monthly_sales(connection, year):
 rows=connection.execute("""
  SELECT substr(s.sale_date,1,7) month, count(distinct s.id) sales, count(i.id) pieces,
         sum(i.gross_cents) gross, sum(i.discount_cents) discount, sum(i.net_cents) net,
         sum(i.supplier_due_cents) piece_cost
  FROM sales s JOIN sale_items i ON i.sale_id=s.id
  WHERE s.sale_date>=? AND s.sale_date<=? GROUP BY substr(s.sale_date,1,7)
 """,(f'{year}-01-01',f'{year}-12-31')).fetchall()
 return {r['month']:dict(r) for r in rows}

def monthly_results(c,start,end):
 rows=c.execute("""WITH movements AS (
  SELECT substr(v.sale_date,1,7) month, i.net_cents revenue,i.supplier_due_cents costs,0 expenses
  FROM sales v JOIN sale_items i ON i.sale_id=v.id
  UNION ALL SELECT substr(spent_at,1,7),0,0,amount_cents FROM expenses)
  SELECT month,sum(revenue) revenue,sum(costs) costs,sum(expenses) expenses,
  sum(revenue-costs-expenses) profit FROM movements
  WHERE (?='' OR month>=?) AND (?='' OR month<=?) GROUP BY month ORDER BY month""",
  (start,start,end,end))
 return {r['month']:dict(r) for r in rows}

@app.route('/reports/nivania')
@auth
def nivania_report():
 rule=request.args.get('rule','compra_percentual')
 status=request.args.get('status','')
 start=request.args.get('start','')
 end=request.args.get('end','')
 if rule not in ('','compra_percentual','venda','compra') or status not in ('','Liberado','Pago','Aguardando cliente'):
  abort(400,'Filtro inválido')
 try:
  for day in (start,end):
   if day:date.fromisoformat(day)
  if start and end and start>end:raise ValueError()
 except ValueError:abort(400,'Período inválido')
 with db() as c:
  items=c.execute("""SELECT i.id,p.code,p.description,v.sale_date,i.repasse_base,
   CASE WHEN i.repasse_base IN ('compra','compra_percentual') THEN i.base_cents ELSE p.purchase END purchase,
   i.supplier_rate_bp rate,i.supplier_due_cents due,i.supplier_extra_cents extra,
   coalesce((SELECT sum(amount_cents) FROM payouts WHERE sale_item_id=i.id),0) paid,
   v.received_cents=v.total_cents eligible
   FROM sale_items i JOIN pieces p ON p.id=i.piece_id JOIN suppliers s ON s.id=p.supplier_id
   JOIN sales v ON v.id=i.sale_id WHERE s.name='Nivania' AND (?='' OR i.repasse_base=?)
   AND (?='' OR v.sale_date>=?) AND (?='' OR v.sale_date<=?) ORDER BY v.sale_date,i.id""",
   (rule,rule,start,start,end,end)).fetchall()
 rows=[]
 for item in items:
  balance=item['due']-item['paid']
  state='Pago' if balance==0 else ('Liberado' if item['eligible'] else 'Aguardando cliente')
  if not status or status==state:
   rows.append(dict(item,state=state,available=balance if item['eligible'] else 0))
 return page(app.jinja_loader.get_source(app.jinja_env,'nivania.html')[0],rows=rows,rule=rule,status=status,start=start,end=end)

@app.route('/reports')
@auth
def reports():
 start=request.args.get('start',date.today().replace(day=1).isoformat())
 end=request.args.get('end',date.today().isoformat())
 try:
  for day in (start,end):
   if day:date.fromisoformat(day)
  if start and end and start>end:raise ValueError()
 except ValueError:abort(400,'Período inválido')
 action=request.args.get('action','')
 if action not in ('','receber','cobrar','parcial','conferir'):abort(400,'Ação inválida')
 client=request.args.get('client','')
 supplier=request.args.get('supplier','')
 status=request.args.get('status','')
 if status not in ('','aberto','pago','atrasado'):abort(400,'Situação inválida')
 with db() as c:
  results=monthly_results(c,start[:7],end[:7])
  clients=c.execute('SELECT id,name FROM customers ORDER BY name,id').fetchall()
  suppliers=c.execute('SELECT id,name FROM suppliers ORDER BY name').fetchall()
  rows=c.execute("""
   SELECT v.*,c.name buyer,
    (SELECT sum(p.purchase) FROM sale_items i JOIN pieces p ON p.id=i.piece_id WHERE i.sale_id=v.id) purchase,
    (SELECT sum((p.purchase*70+50)/100) FROM sale_items i JOIN pieces p ON p.id=i.piece_id WHERE i.sale_id=v.id) reference,
    (SELECT count(*) FROM sale_items i JOIN pieces p ON p.id=i.piece_id WHERE i.sale_id=v.id AND p.purchase IS NULL) missing,
    (SELECT min(due_date) FROM installments WHERE sale_id=v.id AND remaining>0) maturity,
    (SELECT sum(supplier_due_cents) FROM sale_items WHERE sale_id=v.id) payout,
    (SELECT group_concat(p.code || ' · ' || p.description, ', ') FROM sale_items i
     JOIN pieces p ON p.id=i.piece_id WHERE i.sale_id=v.id) products
   FROM sales v JOIN customers c ON c.id=v.customer_id
   WHERE (?='' OR v.sale_date>=?) AND (?='' OR v.sale_date<=?) AND (?='' OR c.id=?)
    AND (?='' OR EXISTS(SELECT 1 FROM sale_items i JOIN pieces p ON p.id=i.piece_id
     WHERE i.sale_id=v.id AND p.supplier_id=?))
   ORDER BY v.sale_date DESC,v.id DESC
  """,(start,start,end,end,client,client,supplier,supplier)).fetchall()
  item_rows=c.execute("""
   SELECT v.id sale_id,v.sale_date,c.name buyer,s.name supplier,p.code,p.description,
    p.purchase,i.net_cents sale_price
   FROM sale_items i JOIN sales v ON v.id=i.sale_id
   JOIN customers c ON c.id=v.customer_id JOIN pieces p ON p.id=i.piece_id
   JOIN suppliers s ON s.id=p.supplier_id
   WHERE (?='' OR v.sale_date>=?) AND (?='' OR v.sale_date<=?)
    AND (?='' OR c.id=?)
    AND (?='' OR s.id=?)
   ORDER BY s.name COLLATE NOCASE,v.sale_date DESC,v.id DESC,i.id
  """,(start,start,end,end,client,client,supplier,supplier)).fetchall()
 today=date.today().isoformat()
 if status=='atrasado':rows=[r for r in rows if r['maturity'] and r['maturity']<today]
 elif status=='aberto':rows=[r for r in rows if r['received_cents']<r['total_cents']]
 elif status=='pago':rows=[r for r in rows if r['received_cents']==r['total_cents']]
 if action=='receber':rows=[r for r in rows if r['received_cents']<r['total_cents']]
 elif action=='cobrar':rows=[r for r in rows if r['maturity'] and r['maturity']<today]
 elif action=='parcial':rows=[r for r in rows if 0<r['received_cents']<r['total_cents']]
 elif action=='conferir':rows=[r for r in rows if r['received_cents']>0]
 sale_ids={r['id'] for r in rows}
 supplier_items=[]
 supplier_summary={}
 for row in item_rows:
  if row['sale_id'] not in sale_ids:
   continue
  item=dict(row)
  item['margin']=item['sale_price']-item['purchase'] if item['purchase'] is not None else None
  item['margin_percent']=(100*item['margin']/item['sale_price']) if item['margin'] is not None and item['sale_price'] else None
  supplier_items.append(item)
  summary=supplier_summary.setdefault(row['supplier'],dict(
   supplier=row['supplier'],pieces=0,purchase=0,sales_with_purchase=0,margin=0,missing=0))
  summary['pieces']+=1
  if row['purchase'] is None:
   summary['missing']+=1
  else:
   summary['purchase']+=row['purchase']
   summary['sales_with_purchase']+=row['sale_price']
   summary['margin']+=row['sale_price']-row['purchase']
 for summary in supplier_summary.values():
  summary['margin_percent']=(100*summary['margin']/summary['sales_with_purchase']) if summary['sales_with_purchase'] else None
 year_links=[dict(year=year,url=url_for('reports',start=f'{year}-01-01',end=f'{year}-12-31',
              client=client,supplier=supplier,action=action,status=status))
             for year in (2027,2028,2029)]
 return page(app.jinja_loader.get_source(app.jinja_env,'reports.html')[0],rows=rows,clients=clients,suppliers=suppliers,
             results=results,action=action,client=client,supplier=supplier,status=status,start=start,end=end,
             supplier_items=supplier_items,supplier_totals=list(supplier_summary.values()),year_links=year_links)

@app.route('/sales-panel')
@auth
def sales_panel():
 year=request.args.get('year',str(date.today().year))
 if not re.fullmatch(r'[1-9][0-9]{3}',year):abort(400,'Ano inválido')
 selected=request.args.get('month',f'{year}-{date.today().month:02}')
 if not re.fullmatch(year+r'-(0[1-9]|1[0-2])',selected):abort(400,'Mês inválido')
 with db() as c:
  results=monthly_results(c,year+'-01',year+'-12')
  totals=monthly_sales(c,year)
  details=c.execute("""SELECT s.sale_date,c.name,p.code,p.description,i.net_cents
    FROM sale_items i JOIN sales s ON s.id=i.sale_id JOIN customers c ON c.id=s.customer_id
    JOIN pieces p ON p.id=i.piece_id WHERE substr(s.sale_date,1,7)=?
    ORDER BY s.sale_date DESC,s.id DESC,i.id""",(selected,)).fetchall()
 return page(app.jinja_loader.get_source(app.jinja_env,'sales_panel.html')[0],
             results=results,months=MONTHS,year=year,totals=totals,selected=selected,details=details,
             net=sum(r['net'] for r in totals.values()))

@app.route('/finance',methods=['GET','POST'])
@auth
def finance():
 with db() as c:
  month=request.args.get('month',date.today().strftime('%Y-%m'))
  if not re.fullmatch(r'[1-9][0-9]{3}-(0[1-9]|1[0-2])',month):abort(400,'Mês inválido')
  if request.method=='POST':
   try:
    category=request.form.get('category','pendente')
    if category not in ('fixo','variavel','pendente'):raise ValueError('Classificação inválida')
    if request.form.get('expense_id'):
     c.execute('UPDATE expenses SET category=? WHERE id=? AND substr(spent_at,1,7)=?',
               (category,int(request.form['expense_id']),month))
    else:
     amount=cents(request.form['amount'])
     description=request.form['description'].strip()
     spent=date.fromisoformat(request.form['spent_at']).isoformat()
     if amount<=0 or not description:raise ValueError('Informe a descrição e um valor positivo')
     c.execute('INSERT INTO expenses(description,amount_cents,spent_at,category) VALUES (?,?,?,?)',
               (description,amount,spent,category))
     month=spent[:7]
    c.commit()
    flash('Lançamento salvo')
    return redirect(url_for('finance',month=month))
   except ValueError as error:flash(str(error))
  # Payout only becomes eligible after full customer payment (conservative v1).
  payable=c.execute('''SELECT si.id,s.name supplier,p.code,si.supplier_due_cents due,COALESCE((SELECT SUM(amount_cents) FROM payouts WHERE sale_item_id=si.id),0) paid,v.id sale_id FROM sale_items si JOIN pieces p ON p.id=si.piece_id JOIN suppliers s ON s.id=p.supplier_id JOIN sales v ON v.id=si.sale_id WHERE v.received_cents=v.total_cents ORDER BY si.id DESC''').fetchall()
  sales=monthly_sales(c,month[:4]).get(month,{})
  entries=c.execute('SELECT * FROM expenses WHERE substr(spent_at,1,7)=? ORDER BY spent_at DESC,id DESC',(month,)).fetchall()
  costs={key:sum(row['amount_cents'] for row in entries if row['category']==key) for key in ('fixo','variavel','pendente')}
  margin=sales.get('net',0)-sales.get('piece_cost',0)-costs['variavel']
 return page(app.jinja_loader.get_source(app.jinja_env,'dre.html')[0],
             month=month,sales=sales,costs=costs,entries=entries,margin=margin,
             result=margin-costs['fixo']-costs['pendente'],payable=payable,
             default_date=date.today().isoformat() if month==date.today().strftime('%Y-%m') else month+'-01',
             years=(2027,2028,2029))

@app.route('/payout/<int:item_id>',methods=['POST'])
@auth
def payout(item_id):
 with db() as c:
  try:
   c.execute('BEGIN IMMEDIATE')
   row=c.execute('''SELECT si.supplier_due_cents due,v.total_cents total,v.received_cents received,COALESCE((SELECT SUM(amount_cents) FROM payouts WHERE sale_item_id=si.id),0) paid FROM sale_items si JOIN sales v ON v.id=si.sale_id WHERE si.id=?''',(item_id,)).fetchone()
   if not row or row['total']!=row['received'] or row['paid']>=row['due']:raise ValueError('Repasse indisponível')
   c.execute('INSERT INTO payouts(sale_item_id,amount_cents,paid_at) VALUES (?,?,?)',(item_id,row['due']-row['paid'],date.today().isoformat()));c.commit();flash('Repasse registrado')
  except ValueError as e:c.rollback();flash(str(e))
 return redirect(url_for('nivania_report',rule='') if request.form.get('origin')=='nivania' else '/finance')

@app.route('/import',methods=['GET','POST'])
@auth
def import_csv():
 abort(403, 'Importação desativada na demonstração.')
 with db() as c:
  if request.method=='POST':
   f=request.files.get('file')
   if not f:flash('Selecione CSV');return redirect('/import')
   raw=f.read();txt=None
   for enc in ('utf-8-sig','cp1252','latin1'):
    try:txt=raw.decode(enc);break
    except UnicodeDecodeError:pass
   reader=csv.DictReader(io.StringIO(txt),delimiter=';');count=0
   for i,r in enumerate(reader,2):
    if not any(str(v).strip() for v in r.values() if v is not None):continue
    description=(r.get('NOME DA PEÇA') or '').strip();code=(r.get('COD') or '').strip();customer=(r.get('CLIENTE') or '').strip()
    issues=[]
    if not description:issues.append('Sem descrição / possível resumo')
    if not code:issues.append('Sem código único')
    if r.get(' Valor Graça ') or r.get('Valor Graça '):issues.append('Conferir vínculo com Graça')
    issues.append('Conferir fornecedor, preço, disponibilidade e recebimentos')
    c.execute('INSERT INTO staging(source_row,raw_data,description,code,customer,issue) VALUES (?,?,?,?,?,?)',(i,str(r),description,code,customer,'; '.join(issues)));count+=1
   c.commit();flash(f'{count} linhas enviadas para validação; nenhum produto foi cadastrado automaticamente')
  rows=c.execute('SELECT * FROM staging ORDER BY id DESC LIMIT 100').fetchall()
 return page('''<h1>Importação segura de planilha</h1><div class="card"><p>Envie o CSV original. Os registros serão guardados em uma área de conferência, sem alterar estoque, vendas ou financeiro.</p><form method="post" enctype="multipart/form-data"><input type="file" name="file" accept=".csv,text/csv" required><button>Importar para conferência</button></form></div><div class="card scroll"><h2>Linhas em validação</h2><table><tr><th>Linha</th><th>Código</th><th>Peça</th><th>Cliente</th><th>Pendências</th></tr>{% for r in rows %}<tr><td>{{r.source_row}}</td><td>{{r.code}}</td><td>{{r.description}}</td><td>{{r.customer}}</td><td>{{r.issue}}</td></tr>{% endfor %}</table></div>''',rows=rows)

def seed_demo():
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  if c.execute('SELECT 1 FROM pieces LIMIT 1').fetchone():
   return
  c.execute("INSERT OR IGNORE INTO locations(name) VALUES ('Mostruário fictício')")
  suppliers = [row['id'] for row in c.execute('SELECT id FROM suppliers ORDER BY id')]
  locations = [row['id'] for row in c.execute('SELECT id FROM locations ORDER BY id')]
  for number, (description, price) in enumerate([
   ('Brinco Aurora', 12900), ('Colar Horizonte', 18900),
   ('Pulseira Orvalho', 9800), ('Anel Eclipse', 14900),
   ('Argola Maré', 11900), ('Pingente Estrela', 8900),
  ], 1):
   location = locations[(number - 1) % len(locations)]
   piece = c.execute('INSERT INTO pieces(code,description,supplier_id,location_id,list_price) VALUES (?,?,?,?,?)',
    (f'DEMO-{number:03d}', description, suppliers[(number - 1) % 3], location, price))
   c.execute('INSERT INTO stock_movements(piece_id,event,location_id) VALUES (?,?,?)',
    (piece.lastrowid, 'entrada', location))

if __name__=='__main__':
 init();seed_demo();app.run(host='127.0.0.1',port=int(os.environ.get('PORT','5000')),debug=False)
