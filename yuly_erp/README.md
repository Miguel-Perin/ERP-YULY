# Teste no Windows

Extraia o ZIP e execute INICIAR_ERP.bat. As instruções estão em LEIA_PRIMEIRO_WINDOWS.txt. Esse modo utiliza requirements-windows.txt e dados de demonstração salvos no computador.

# Yuly Rios Acessórios Finos

Pacote de demonstração para um servidor compartilhado por dois iPhones. Contém seis peças e três consignantes fictícias. A senha é definida na hospedagem e o mesmo login pode ser usado nos dois aparelhos pelo proprietário. Operações aparecem no outro aparelho ao atualizar a página.

As três regras comerciais usam 55% do líquido, 30% do líquido mais R$ 30 por peça e 30% do líquido. Cada venda conserva os valores históricos. O repasse é liberado após o recebimento integral. Recebimentos parciais ficam registrados até a quitação. Cada peça pode ser vendida uma única vez.

## Implantação proposta

O arquivo render.yaml configura um serviço Python no Render com um disco persistente de 1 GB. Esse serviço utiliza um plano pago. Confira o valor apresentado no painel antes de contratar. A implantação depende de acesso ao repositório e à conta de hospedagem. Este pacote foi testado localmente e ainda precisa de validação no serviço e no Safari.

1. Coloque o conteúdo desta pasta na raiz do repositório privado consultorperin/yuly-rios-erp. Confira e retire dos arquivos enviados qualquer CSV original, banco de dados e arquivo de senha. O .gitignore impede novos arquivos CSV e bancos de entrarem por padrão.
2. No Render, conecte o repositório privado e crie um Blueprint a partir de render.yaml.
3. Revise o custo e autorize a contratação somente se concordar. Informe ERP_ADMIN_PASSWORD com pelo menos 12 caracteres. A chave da sessão é gerada pelo serviço.
4. Mantenha uma única instância do servidor com o disco persistente. O banco SQLite fica em /var/data/erp-demo.sqlite3. Arquivos colocados fora do disco podem ser perdidos em reinicializações e novas implantações.
5. Abra a URL HTTPS fornecida pelo serviço nos dois iPhones. Entre com Yuly e a senha configurada em ERP_ADMIN_PASSWORD. Use apenas dados fictícios.
6. Em ambos os aparelhos, tente vender a mesma peça. Confirme que apenas uma venda foi aceita. Registre um recebimento parcial, conclua o recebimento e registre o repasse. Atualize a página do outro aparelho a cada etapa.

Referências de implantação e planos em https://render.com/docs/blueprint-spec e https://render.com/docs/compute-plans. Preços em https://render.com/pricing.

## Backups

A opção Backup gera uma cópia consistente do banco de demonstração. Guarde-a em um local privado. Essa cópia exclui credenciais e tentativas de login. Para restaurar, pare o serviço, substitua o banco no disco por uma cópia válida e reinicie. A conta será recriada a partir das variáveis de ambiente. Antes de qualquer uso real, implemente e teste backups automáticos e o procedimento de restauração.

## Executar em outro servidor

O Dockerfile permite executar a aplicação com Python 3.12 e Gunicorn. Monte um volume persistente gravável pelo usuário erp em /data e informe SECRET_KEY, ERP_ADMIN_USER e ERP_ADMIN_PASSWORD. Publique exclusivamente por um proxy HTTPS, mantendo ERP_COOKIE_SECURE=1. O SQLite requer um único servidor para esta demonstração.

Para desenvolvimento local, use Python 3.12, instale requirements.txt e configure SECRET_KEY e ERP_ADMIN_PASSWORD no ambiente. Defina ERP_DB para um arquivo novo e exclusivo da demonstração e ERP_COOKIE_SECURE=0 somente no teste local HTTP. Execute python app.py. O arquivo .env.example serve como referência de variáveis e não é carregado automaticamente.

## Verificações realizadas

O arquivo verificar_demo.py executa os testes usando bancos temporários e duas sessões. Execute python verificar_demo.py após instalar requirements.txt. Foram verificados o bloqueio de venda concorrente da mesma peça, as três regras de repasse, o histórico contratual, recebimentos parciais e superiores ao saldo, repasses repetidos, autenticação, proteção CSRF, backup e entradas monetárias inválidas. O container Docker e o serviço Render ainda não foram executados.

## Escopo da demonstração

Uma peça por venda, dois depósitos fictícios, recebimentos, repasses, despesas e resultado gerencial preliminar. A DRE usa a participação bruta da loja e as despesas registradas. Tributos, taxas, devoluções e cancelamentos precisam de implementação antes do uso operacional. A importação de planilhas está desativada. Os campos de cadastro aceitam texto livre, portanto utilize apenas nomes fictícios nos testes. A tela identifica o ambiente de demonstração.

O login é único para o proprietário nos dois aparelhos. Se outra pessoa for operar, implemente contas individuais e permissões antes de inserir dados reais. O pacote inclui proteção de formulários, cookies de sessão restritos a HTTPS por padrão, expiração da sessão e limite de tentativas de login por endereço observado pelo servidor.
