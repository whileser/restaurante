# Sistema do restaurante em Django

Versão Django independente do sistema PHP. Esta pasta não modifica nem substitui
os arquivos PHP existentes.

## Banco de dados existente

O projeto mapeia as tabelas atuais do MySQL/MariaDB com `managed = False`.
Assim, o Django consulta e grava nas tabelas do sistema, mas não cria nem altera
o esquema do banco. **Não execute `manage.py migrate` neste projeto.**

1. Crie um ambiente virtual e instale as dependências:

   ```powershell
   cd sistema_django
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   ```

2. Copie `.env.example` para `.env` e preencha as credenciais do mesmo banco
   configurado no PHP. Defina também um `DJANGO_SECRET_KEY` aleatório. O arquivo
   `.env` é local e não deve ser compartilhado ou enviado ao Git.

3. Confirme que o banco já contém as tabelas e colunas usadas pela versão PHP.
   Algumas funcionalidades dependem das migrações SQL existentes na raiz do
   projeto (pedidos online, status dos pedidos, integrações de pagamento,
   modelo de prêmio da fidelidade, imagem e venda online). Não aplique uma
   migração novamente se ela já foi executada.

4. Verifique e inicie o servidor local:

   ```powershell
   python manage.py check
   python manage.py runserver 127.0.0.1:8001
   ```

   Acesse `http://127.0.0.1:8001/`. O login usa os usuários atuais da tabela
   `usuarios`; hashes bcrypt salvos pelo PHP são aceitos.

As sessões são assinadas em cookie para não adicionar uma tabela de sessão ao
banco. O código de acesso usa proteção CSRF e respeita as permissões por módulo
da tabela `usuario_permissoes`.

## Módulos

Inclui painel, clientes, estoque, comandas, produtos de venda e vínculo com
estoque, caixa/vendas e comandas abertas, impressão de recibos, relatórios CSV,
fidelidade, códigos promocionais, acompanhamento de pedidos, usuários/permissões,
configurações de pagamento e pedido público com rastreamento.

As credenciais e configurações dos gateways são lidas/salvas na tabela já
existente `pagseguro_config`. A criação de cobranças nos provedores (PagSeguro,
Pagar.me e Asaas) não foi portada; por isso, o pedido público nesta versão
permite pagamento em dinheiro na retirada/entrega, e informa que cartão/PIX
online ainda não estão habilitados.
