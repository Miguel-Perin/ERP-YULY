import os, tempfile, sys, re, secrets, sqlite3, threading
from concurrent.futures import ThreadPoolExecutor
root = tempfile.TemporaryDirectory()
os.environ.update(SECRET_KEY=secrets.token_urlsafe(48), ERP_ADMIN_PASSWORD=secrets.token_urlsafe(24), ERP_DB=root.name+'/test.sqlite3', ERP_COOKIE_SECURE='0')
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))
import app as m
m.init()
m.seed_demo()

def token(client, path):
 response=client.get(path)
 assert response.status_code==200, (path,response.status_code)
 match=re.search('name="csrf_token" value="([^"]+)"',response.text)
 assert match, path
 return match[1]

def login():
 client=m.app.test_client()
 csrf=token(client,'/login')
 assert client.post('/login',data=dict(username='admin',password=os.environ['ERP_ADMIN_PASSWORD'],csrf_token=csrf)).status_code==302
 return client

def post(client,path,data):
 with client.session_transaction() as session:
  csrf=session['csrf']
 return client.post(path,data={**data,'csrf_token':csrf})

first,second=login(),login()
navigation=first.get('/').text
assert navigation.index('href="/"')<navigation.index('href="/sales"')
for path in ('/','/pieces','/sales','/finance','/healthz'):
 assert first.get(path).status_code==200, path
assert m.app.test_client().get('/pieces').status_code==302
assert first.post('/pieces',data={}).status_code==400
assert first.get('/import').status_code==403
assert first.get('/logout').status_code==405
# Both sessions submit a sale for the same unique piece concurrently.
token(first,'/sales')
token(second,'/sales')
barrier=threading.Barrier(2)
def sell(client):
 barrier.wait()
 return post(client,'/sales',dict(piece_id=1,gross='100',discount='0',customer='Cliente fictícia')).status_code
with ThreadPoolExecutor(max_workers=2) as pool:
 assert sorted(pool.map(sell,[first,second]))==[200,302]
with m.db() as c:
 assert c.execute('SELECT COUNT(*) FROM sales').fetchone()[0]==1
 assert c.execute('SELECT supplier_due_cents FROM sale_items').fetchone()[0]==5500
assert 'Cliente fictícia' in second.get('/sales').text
# Payout blocked before full payment, including after partial payment.
token(first,'/finance')
post(first,'/payout/1',{})
with m.db() as c: assert c.execute('SELECT COUNT(*) FROM payouts').fetchone()[0]==0
post(first,'/receive/1',dict(amount='40'))
post(second,'/payout/1',{})
with m.db() as c: assert c.execute('SELECT COUNT(*) FROM payouts').fetchone()[0]==0
post(second,'/receive/1',dict(amount='70'))
with m.db() as c: assert c.execute('SELECT received_cents FROM sales').fetchone()[0]==4000
post(second,'/receive/1',dict(amount='60'))
post(first,'/payout/1',{})
post(second,'/payout/1',{})
with m.db() as c:
 assert c.execute('SELECT SUM(amount_cents) FROM payouts').fetchone()[0]==5500
# Fixed fee and percentage, historical rule values, discount limit.
post(first,'/sales',dict(piece_id=2,gross='100',discount='0',customer='Cliente B fictícia'))
with m.db() as c:
 row=c.execute('SELECT * FROM sale_items WHERE piece_id=2').fetchone()
 assert row['supplier_due_cents']==6000 and row['supplier_extra_cents']==3000
 c.execute('UPDATE suppliers SET rate_bp=1000 WHERE id=2')
 assert c.execute('SELECT supplier_rate_bp FROM sale_items WHERE piece_id=2').fetchone()[0]==3000
post(first,'/sales',dict(piece_id=5,gross='20',discount='0',customer='Cliente C fictícia'))
with m.db() as c: assert c.execute('SELECT status FROM pieces WHERE id=5').fetchone()[0]=='disponivel'
post(first,'/sales',dict(piece_id=3,gross='100',discount='10',customer='Cliente D fictícia'))
with m.db() as c: assert c.execute('SELECT supplier_due_cents FROM sale_items WHERE piece_id=3').fetchone()[0]==2700
for amount in ('NaN','Infinity','-Infinity','1e9999'):
 try: m.cents(amount)
 except ValueError: pass
 else: raise AssertionError(amount)
backup=first.get('/backup')
assert backup.status_code==200
snap=sqlite3.connect(':memory:')
snap.deserialize(backup.data)
assert snap.execute('SELECT COUNT(*) FROM users').fetchone()[0]==0
assert snap.execute('SELECT COUNT(*) FROM sales').fetchone()[0]==3
assert m.app.test_client().get('/backup').status_code==302
print('PASSOU: navegação, duas sessões, venda concorrente única, três regras de repasse, histórico, descontos, recebimento parcial, excesso de recebimento, repasse bloqueado/duplicado, CSRF, autenticação, backup e valores inválidos.')
# Compra Nivania, venda com duas parcelas e cobrança parcial.
post(first,'/customers',dict(name='Cliente de teste',notes='Cobrar à tarde'))
with m.db() as c:
 client=c.execute("SELECT id FROM customers WHERE notes='Cobrar à tarde'").fetchone()[0]
 c.execute("UPDATE suppliers SET rate_bp=3000 WHERE id=2")
assert 'Cobrar à tarde' in first.get('/customers/'+str(client)).text
product=dict(code='NIV-TESTE',description='Peça de teste',price='200',purchase='100',rate='30',supplier='2',location='1',repasse_base='compra')
assert post(first,'/pieces',{**product,'supplier':'1'}).status_code==200
assert post(first,'/pieces',product).status_code==302
with m.db() as c:
 piece=c.execute('SELECT id FROM pieces WHERE code=?',(product['code'],)).fetchone()[0]
sale=dict(piece_id=piece,gross='200',discount='20',customer_id=client,due_date=['2099-01-01','2099-02-01'],scheduled_amount=['90','90'])
assert post(first,'/sales',{**sale,'scheduled_amount':['100','90']}).status_code==200
assert post(first,'/sales',sale).status_code==302
with m.db() as c:
 item=c.execute('SELECT * FROM sale_items WHERE piece_id=?',(piece,)).fetchone()
 assert item['base_cents']==10000 and item['supplier_due_cents']==6000
 sid=item['sale_id']
post(first,'/receive/'+str(sid),dict(amount='100'))
with m.db() as c:
 assert [r[0] for r in c.execute('SELECT remaining FROM installments WHERE sale_id=? ORDER BY due_date',(sid,))]==[0,8000]
query=f'/reports?client={client}&supplier=2&status='
assert 'NIV-TESTE' in first.get(query+'aberto').text
assert 'NIV-TESTE' not in first.get(query+'pago').text
assert '2099-02-01' in first.get(query+'aberto').text
print('PASSOU: observações, base de compra exclusiva, parcelas, saldo e filtros combinados.')

# A nova negociação independe do preço final e preserva o histórico anterior.
for code, gross in [('N-150','150'),('N-200','200')]:
 data={**product,'code':code,'price':gross,'nivania_rate':'70'}
 del data['rate'],data['repasse_base']
 assert post(first,'/pieces',data).status_code==302
 with m.db() as c:
  pid=c.execute('SELECT id FROM pieces WHERE code=?',(code,)).fetchone()[0]
 assert post(first,'/sales',dict(piece_id=pid,gross=gross,discount='10',customer_id=client)).status_code==302
 with m.db() as c:
  snapshot=c.execute('SELECT base_cents,supplier_rate_bp,supplier_extra_cents,supplier_due_cents FROM sale_items WHERE piece_id=?',(pid,)).fetchone()
  assert tuple(snapshot)==(10000,7000,0,7000)
assert 'N-150' in first.get('/reports/nivania').text
assert 'N-150' not in first.get('/reports/nivania?status=Liberado').text
with m.db() as c:
 item=c.execute("SELECT i.id,i.sale_id FROM sale_items i JOIN pieces p ON p.id=i.piece_id WHERE p.code='N-150'").fetchone()
post(first,'/receive/'+str(item['sale_id']),dict(amount='140'))
assert 'N-150' in first.get('/reports/nivania?status=Liberado').text
post(first,'/payout/'+str(item['id']),dict(origin='nivania'))
assert 'N-150' in first.get('/reports/nivania?status=Pago').text
assert 'N-150' not in first.get('/reports/nivania?status=Liberado').text
for mode,expected in [('venda',9000),('compra_percentual',7000)]:
 code='MOD-'+mode
 data={**product,'repasse_base':'venda','nivania_mode':mode,'code':code}
 if mode=='compra_percentual':data['nivania_rate']='70'
 assert post(first,'/pieces',data).status_code==302
 with m.db() as c:
  pid=c.execute('SELECT id FROM pieces WHERE code=?',(code,)).fetchone()[0]
 assert post(first,'/sales',dict(piece_id=pid,gross='200',discount='0',customer_id=client)).status_code==302
 with m.db() as c:
  assert c.execute('SELECT supplier_due_cents FROM sale_items WHERE piece_id=?',(pid,)).fetchone()[0]==expected
 assert code in first.get('/reports/nivania?rule='+mode).text
assert post(first,'/customers',dict(name='Ficha mínima')).status_code==302
with m.db() as c:
 fid=c.execute("SELECT id FROM customers WHERE name='Ficha mínima'").fetchone()[0]
path=f'/customers/{fid}'
assert post(first,path,dict(name='Ficha mínima',cpf='000.000.000-00',address='Rua de teste 100')).status_code==302
assert 'Rua de teste 100' in first.get(path).text
assert '000.000.000-00' in first.get(path).text
assert post(first,'/customers',dict(name='   ')).status_code==200
with m.db() as c:
 c.execute("UPDATE installments SET due_date='2000-01-01' WHERE sale_id=? AND remaining>0",(sid,))
for action in ('parcial','receber','cobrar','conferir'):
 report=first.get('/reports?start=&end=&action='+action).text
 assert 'NIV-TESTE' in report and 'Total filtrado' in report
assert 'N-150' not in first.get('/reports?action=parcial').text
isolated=first.get(f'/reports?client={client}&supplier=2&action=parcial').text
assert m.app.jinja_env.filters['brl'](7000) in isolated and m.app.jinja_env.filters['brl'](8000) in isolated
assert 'Cobrar parcelas vencidas' in first.get('/').text
from PIL import Image
from io import BytesIO
from pillow_heif import register_heif_opener
register_heif_opener()
photo=BytesIO()
Image.new('RGB',(60,40),'orange').save(photo,format='HEIF')
photo.seek(0)
assert post(first,'/pieces',{**product,'code':'PHOTO-TEST','camera':(photo,'camera.heic')}).status_code==302
with m.db() as c:
 image_id,pid=c.execute('SELECT id,piece_id FROM product_photos').fetchone()
assert Image.open(BytesIO(first.get('/photos/'+str(image_id)).data)).format=='JPEG'
assert m.app.test_client().get('/photos/'+str(image_id)).status_code==302
assert post(first,'/pieces/'+str(pid)+'/photos',{'gallery':(BytesIO(b'bad'),'bad.jpg')}).status_code==302
assert post(first,f'/customers/{client}/exclude',{}).status_code==302
assert f'href="/customers/{client}"' not in first.get('/customers').text
assert 'NIV-TESTE' in first.get(f'/customers/{client}').text
assert 'NIV-TESTE' in first.get('/reports').text
assert 'Venda não concluída' in post(first,'/sales',dict(customer_id=client,piece_id=pid,gross='200',discount='0')).text
client_data=dict(customer='Cliente Edição',piece_id=pid,gross='200',discount='0',due_date='2099-01-01',scheduled_amount='50')
assert post(first,'/sales',client_data).status_code==302
with m.db() as c:
 row=c.execute('SELECT * FROM sales ORDER BY id DESC LIMIT 1').fetchone()
 iid=c.execute('SELECT id FROM sale_items WHERE sale_id=?',(row['id'],)).fetchone()[0]
 parcel=c.execute('SELECT id FROM installments WHERE sale_id=?',(row['id'],)).fetchone()[0]
path=f"/sales/{row['id']}/manage"
def revision(path):
 return re.search('name="version" value="([^"]+)"', first.get(path).text)[1]
edit=dict(action='edit',version=revision(path),customer_id=row['customer_id'],sale_date=row['sale_date'])
edit.update({f'gross_{iid}':'180',f'discount_{iid}':'10',f'date_{parcel}':'2099-02-01',f'amount_{parcel}':'120'})
assert post(first,path,edit).status_code==302
with m.db() as c:
 assert c.execute('SELECT total_cents FROM sales WHERE id=?',(row['id'],)).fetchone()[0]==17000
 assert c.execute('SELECT remaining FROM installments WHERE id=?',(parcel,)).fetchone()[0]==12000
assert post(first,path,dict(action='delete',version=edit['version'])).status_code==200
assert post(first,path,dict(action='delete',version=revision(path))).status_code==302
with m.db() as c:
 assert not c.execute('SELECT 1 FROM installments WHERE id=?',(parcel,)).fetchone()
 assert c.execute('SELECT status FROM pieces WHERE id=?',(pid,)).fetchone()[0]=='disponivel'
assert post(first,'/sales',client_data).status_code==302
assert first.get(path).status_code==404
# Excluir venda parcial e venda quitada com repasse.
for sale_id in (sid,1):
 path=f'/sales/{sale_id}/manage'
 with m.db() as c:
  items=c.execute('SELECT id,piece_id FROM sale_items WHERE sale_id=?',(sale_id,)).fetchall()
  assert c.execute('SELECT count(*) FROM receipts WHERE sale_id=?',(sale_id,)).fetchone()[0]>0
  before=c.execute('SELECT count(*) FROM receipts WHERE sale_id!=?',(sale_id,)).fetchone()[0]
  if sale_id==1:assert c.execute('SELECT count(*) FROM payouts WHERE sale_item_id=?',(items[0]['id'],)).fetchone()[0]>0
 assert post(first,path,dict(action='delete',version=revision(path))).status_code==302
 with m.db() as c:
  for table in ('receipts','installments','sale_items'):
   assert not c.execute(f'SELECT 1 FROM {table} WHERE sale_id=?',(sale_id,)).fetchone()
  assert c.execute('SELECT count(*) FROM receipts').fetchone()[0]==before
  for item in items:
   assert not c.execute('SELECT 1 FROM payouts WHERE sale_item_id=?',(item['id'],)).fetchone()
   assert c.execute('SELECT status FROM pieces WHERE id=?',(item['piece_id'],)).fetchone()[0]=='disponivel'
  assert not c.execute('PRAGMA foreign_key_check').fetchall()
 assert first.get(path).status_code==404
assert re.search(r'id="rate"[^>]*value="50"',first.get('/pieces').text)
for code,custom,expected in [('PADRAO50',{},5000),('AJUSTE35',{'rate':'35'},3500)]:
 data=dict(code=code,description='Teste de comissão',supplier='1',location='1',price='200',purchase='100',**custom)
 assert post(first,'/pieces',data).status_code==302
 with m.db() as c:
  assert c.execute('SELECT commission_bp FROM pieces WHERE code=?',(code,)).fetchone()[0]==expected
with m.db() as c:
 ids=[r[0] for r in c.execute("SELECT id FROM pieces WHERE code IN ('PADRAO50','AJUSTE35') ORDER BY id")]
basket=dict(customer='Compra conjunta',piece_id=ids,gross=['100','200'],discount=['10','20'],due_date='2099-03-01',scheduled_amount='270')
assert post(first,'/sales',{**basket,'piece_id':[ids[0],ids[0]]}).status_code==200
assert post(first,'/sales',basket).status_code==302
with m.db() as c:
 sale=c.execute('SELECT * FROM sales ORDER BY id DESC LIMIT 1').fetchone()
 assert sale['total_cents']==27000 and sale['discount_cents']==3000
 assert c.execute('SELECT count(*) FROM sale_items WHERE sale_id=?',(sale['id'],)).fetchone()[0]==2
 c.execute("INSERT INTO expenses(description,amount_cents,spent_at,category) VALUES ('Teste',5000,'2098-04-01','fixo')")
 assert m.monthly_results(c,'2098-04','2098-04')['2098-04']['profit']==-5000
for target,units in [('0','0'),('','5'),('','')]:
 path='/goals?year=2098&month=2098-04'
 assert post(first,path,dict(month='2098-04',target=target,units=units)).status_code==302
 assert first.get(path).status_code==200
 with m.db() as c:
  goal=c.execute("SELECT * FROM monthly_goals WHERE month='2098-04'").fetchone()
  assert bool(goal['target_blank'])==(target=='') and goal['units']==(int(units) if units else None)
for path in ('/reports?start=2098-04-01&end=2098-04-30','/sales-panel?year=2098&month=2098-04'):
 report=first.get(path)
 assert report.status_code==200 and m.fmt(-5000) in report.text and 'Imprimir / salvar PDF' in report.text
for year in (2027,2028,2029):
 assert first.get(f'/cash?year={year}').status_code==200
 assert first.get(f'/finance?month={year}-04').status_code==200
 assert str(year) in first.get(f'/indicators?year={year}').text
 assert str(year) in first.get(f'/reports?start={year}-01-01&end={year}-12-31').text
sales_page=first.get('/sales').text
assert 'Falta receber' in sales_page
with m.db() as c:
 outstanding=c.execute('SELECT coalesce(sum(total_cents-received_cents),0) FROM sales WHERE received_cents<total_cents').fetchone()[0]
c.close()
assert m.fmt(outstanding) in first.get('/').text
report=first.get('/reports?start=&end=').text
margin_section=report.split('id="supplier-margins"',1)[1]
assert 'N-150' in margin_section and m.fmt(10000) in margin_section
assert m.fmt(14000) in margin_section and m.fmt(4000) in margin_section
print('PASSOU: anos 2027-2029, recebíveis globais e margens por fornecedor.')
