# API de Consulta — Dispetral / Suri

API que lê o catálogo e devolve o dado EXATO de cada produto.
Resolve a alucinação da Suri: a base fica no servidor, nunca no contexto da IA.

## Rodar local
```
pip install -r requirements.txt
python main.py
```
Testar: http://localhost:8000/produto?codigo=AW46

## Deploy no Railway (gratuito)
1. Suba esta pasta num repositório GitHub (inclua os dois .md do catálogo)
2. railway.app -> New Project -> Deploy from GitHub
3. Settings -> Networking -> Generate Domain
4. URL final: https://sua-api.up.railway.app

## Endpoints
- GET /                      -> validação (health check)
- GET /produto?codigo=AW46   -> consulta um produto

## Resposta (produto disponível)
```json
{
  "encontrado": true,
  "disponivel": true,
  "produto": {
    "codigoDispetral": "AW46",
    "codigoPesquisado": "AW46",
    "descricao": "OLEO HIDRAULICO MINERAL ISO VG 46 B20LTS INGRAX",
    "precoVenda": "520",
    "estoque": 188,
    "valorIpi": null
  }
}
```

## Resposta (item zerado -> correspondentes automáticos)
```json
{
  "encontrado": true,
  "disponivel": false,
  "produto": { ... },
  "correspondentes": [ { "codigoDispetral": "...", "estoque": 50 } ]
}
```

## Na Suri (Requisição HTTP no fluxo)
URL: https://sua-api.up.railway.app/produto?codigo=@User.Variables.codigoPesquisado
Método: GET
Retorno: marcar "Armazenar retorno em variáveis de contato"
  Caminho: produto.estoque        -> variável: estoque
  Caminho: produto.precoVenda     -> variável: preco
  Caminho: produto.descricao      -> variável: descricao
  Caminho: produto.codigoDispetral-> variável: codDispetral

Depois a Suri monta a resposta usando @User.Variables.* — dados exatos, sem alucinar.

## Atualizar estoque/preço
Rode seu .bat para gerar os .md atualizados, substitua no repositório e o Railway
redeploya sozinho. Para atualização em tempo real, a API pode ler direto do ERP depois.
