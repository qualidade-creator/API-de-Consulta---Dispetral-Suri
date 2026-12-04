# ============================================================
#  API de Consulta — Dispetral / Suri
#  A base fica AQUI, no servidor. A Suri só pergunta pelo código.
#  Zero alucinação: a API lê a linha exata e devolve o dado real.
# ============================================================

from fastapi import FastAPI, Query
from fastapi.responses import JSONResponse
import pandas as pd
import unicodedata
import re
import os

def _norm_texto(t):
    t = unicodedata.normalize('NFKD', str(t)).encode('ASCII', 'ignore').decode('ASCII')
    return t.lower().strip()

app = FastAPI(title="API de Consulta Dispetral")

# ------------------------------------------------------------
# CONFIG — caminho das bases (ao subir no servidor, ficam junto)
# ------------------------------------------------------------
PASTA = os.path.dirname(os.path.abspath(__file__))
ARQ_CATALOGO       = os.path.join(PASTA, "catalogo_produtos.md")
ARQ_CORRESPONDENTE = os.path.join(PASTA, "catalogo_correspondentes.md")

# ------------------------------------------------------------
# Leitura robusta de tabela markdown (lida com | nas descrições)
# ------------------------------------------------------------
def ler_md_tabela(caminho):
    linhas = []
    n_colunas = None
    with open(caminho, "r", encoding="utf-8", errors="replace") as f:
        for linha in f:
            linha = linha.strip()
            if not linha or linha.startswith("#"):
                continue
            if re.match(r"^\|[\s\-\|]+\|$", linha):
                continue
            if "|" in linha:
                partes = [c.strip() for c in linha.strip("|").split("|")]
                if n_colunas is None:
                    n_colunas = len(partes)
                    linhas.append(partes)
                else:
                    if len(partes) > n_colunas:
                        partes = partes[:n_colunas]
                    elif len(partes) < n_colunas:
                        partes += [""] * (n_colunas - len(partes))
                    linhas.append(partes)
    return pd.DataFrame(linhas[1:], columns=linhas[0])

def normalizar_cols(df):
    df.columns = [c.strip().lower() for c in df.columns]
    return df

# ------------------------------------------------------------
# Carregar as bases UMA vez, quando a API inicia (fica em memória do servidor)
# ------------------------------------------------------------
print("Carregando catálogo...")
df_cat = normalizar_cols(ler_md_tabela(ARQ_CATALOGO))

# Padronizar nomes de coluna
mapa = {}
for col in df_cat.columns:
    if "codorigem" in col:    mapa[col] = "codorigem"
    elif col == "codigo":     mapa[col] = "codigo"
    elif "descricao" in col:  mapa[col] = "descricao"
    elif "precovenda" in col: mapa[col] = "precovenda"
    elif "valoripi" in col:   mapa[col] = "valoripi"
    elif "estoque" in col:    mapa[col] = "estoquetotal"
df_cat = df_cat.rename(columns=mapa)

# Normalizar para busca (maiúsculo, sem espaço)
df_cat["codigo_norm"]    = df_cat["codigo"].astype(str).str.strip().str.upper()
df_cat["codorigem_norm"] = df_cat["codorigem"].astype(str).str.strip().str.upper()
df_cat["est_num"] = pd.to_numeric(df_cat["estoquetotal"], errors="coerce").fillna(0)
# Descrição normalizada (sem acento, minúscula) para busca por texto
df_cat["desc_norm"] = df_cat["descricao"].map(_norm_texto)

# Carregar correspondentes (se existir)
df_corr = None
if os.path.exists(ARQ_CORRESPONDENTE):
    df_corr = normalizar_cols(ler_md_tabela(ARQ_CORRESPONDENTE))
    cmap = {}
    for col in df_corr.columns:
        if col == "codorigem":          cmap[col] = "codorigem"
        elif "codcorrespondente" in col: cmap[col] = "codcorrespondente"
        elif "descricao" in col:         cmap[col] = "descricao"
        elif "precovenda" in col:        cmap[col] = "precovenda"
        elif "valoripi" in col:          cmap[col] = "valoripi"
        elif "estoque" in col:           cmap[col] = "estoquetotal"
    df_corr = df_corr.rename(columns=cmap)
    df_corr["codorigem_norm"] = df_corr["codorigem"].astype(str).str.strip().str.upper()
    df_corr["est_num"] = pd.to_numeric(df_corr["estoquetotal"], errors="coerce").fillna(0)

print(f"Catálogo carregado: {len(df_cat)} linhas")

# ------------------------------------------------------------
# Carregar o mapa codProduto -> codItem (código interno)
# dim_coditem.csv tem as colunas: codProduto, codItem
# ------------------------------------------------------------
ARQ_DIM = os.path.join(PASTA, "dim_coditem.csv")
MAPA_CODITEM = {}
if os.path.exists(ARQ_DIM):
    dim = pd.read_csv(ARQ_DIM)
    dim["codprod_norm"] = dim["codProduto"].astype(str).str.strip().str.upper()
    # Dicionário { CODORIGEM: codItem } — busca instantânea
    MAPA_CODITEM = dict(zip(dim["codprod_norm"], dim["codItem"]))
    print(f"Mapa codItem carregado: {len(MAPA_CODITEM)} produtos")


def obter_coditem(codorigem):
    """Retorna o codItem (código interno) do CodOrigem, ou None se não houver."""
    chave = str(codorigem).strip().upper()
    valor = MAPA_CODITEM.get(chave)
    if valor is None:
        return None
    # Garantir que vai como string limpa no JSON (sem .0 de float)
    try:
        return str(int(valor))
    except (ValueError, TypeError):
        return str(valor)


# ------------------------------------------------------------
# Função auxiliar — monta a resposta de um produto a partir da linha
# ------------------------------------------------------------
def montar_produto(linha, codigo_pesquisado):
    ipi = linha.get("valoripi", "")
    try:
        ipi_num = float(str(ipi).replace(",", "."))
    except (ValueError, TypeError):
        ipi_num = 0

    return {
        "codigoDispetral":  linha["codorigem"],
        "codItem":          obter_coditem(linha["codorigem"]),
        "codigoPesquisado": codigo_pesquisado,
        "descricao":        linha["descricao"],
        "precoVenda":       linha["precovenda"],
        "estoque":          int(linha["est_num"]),
        "valorIpi":         ipi if ipi_num > 0 else None,
    }


# ------------------------------------------------------------
# ENDPOINT UNIFICADO — a Suri sempre chama este.
# Tenta como CÓDIGO primeiro; se não achar, busca por DESCRIÇÃO.
# ------------------------------------------------------------
@app.get("/consulta")
def consulta_unificada(q: str = Query(..., description="Código OU descrição digitada pelo cliente")):
    """
    RETORNO SEMPRE NO MESMO FORMATO, seja busca por código ou descrição:

    {
      "encontrado": true/false,
      "tipoBusca": "codigo" | "descricao",
      "quantidade": N,
      "resultados": [ {produto}, {produto}, ... ],   <- SEMPRE um array
      "correspondentes": [ ... ]                      <- só quando item zerado/ausente
    }

    - Busca por código: 'resultados' tem 1 item (ou vazio + correspondentes).
    - Busca por descrição: 'resultados' tem até 5 itens.
    A Suri sempre lê de resultados[0], resultados[1]... — caminho fixo.
    """
    termo = str(q).strip()
    cod = termo.upper()

    # --- Tentativa 1: código exato ---
    achou_cod = df_cat[df_cat["codigo_norm"] == cod]
    if not achou_cod.empty:
        codorigem = achou_cod.iloc[0]["codorigem_norm"]
        todas = df_cat[df_cat["codorigem_norm"] == codorigem]
        com_estoque = todas[todas["est_num"] > 0]

        if not com_estoque.empty:
            linha = com_estoque.sort_values("est_num", ascending=False).iloc[0]
            return {
                "encontrado": True,
                "tipoBusca": "codigo",
                "disponivel": True,
                "quantidade": 1,
                "resultados": [montar_produto(linha, termo)],
                "correspondentes": [],
            }
        else:
            # Código existe mas está zerado -> correspondentes
            linha = todas.iloc[0]
            return {
                "encontrado": True,
                "tipoBusca": "codigo",
                "disponivel": False,
                "quantidade": 0,
                "resultados": [],
                "produtoZerado": montar_produto(linha, termo),
                "correspondentes": buscar_correspondentes(codorigem),
            }

    # --- Tentativa 2: busca por descrição ---
    resultado_desc = buscar_por_descricao(termo=termo)
    if resultado_desc.get("encontrado"):
        return {
            "encontrado": True,
            "tipoBusca": "descricao",
            "disponivel": True,
            "quantidade": resultado_desc["quantidade"],
            "resultados": resultado_desc["resultados"],
            "correspondentes": [],
        }

    # --- Nada por descrição: tenta correspondentes do termo como código ---
    corr = buscar_correspondentes(cod)
    return {
        "encontrado": False,
        "tipoBusca": "nenhum",
        "disponivel": False,
        "quantidade": 0,
        "resultados": [],
        "correspondentes": corr,
    }


# ------------------------------------------------------------
# ENDPOINT POR CÓDIGO (usado internamente e disponível solto)
# ------------------------------------------------------------
@app.get("/produto")
def consultar_produto(codigo: str = Query(..., description="Código pesquisado pelo cliente")):
    """
    Busca o código exato na base e aplica a regra de múltiplas ocorrências:
    - localiza o código em 'codigo'
    - pega o CodOrigem dele
    - verifica TODAS as linhas desse CodOrigem
    - se qualquer uma tiver estoque > 0, o item está disponível
    """
    cod = str(codigo).strip().upper()

    # 1. Localizar o código exato na coluna 'codigo'
    achou = df_cat[df_cat["codigo_norm"] == cod]

    if achou.empty:
        # Código não existe no catálogo principal
        return JSONResponse(content={
            "encontrado": False,
            "motivo": "codigo_nao_encontrado",
            "mensagem": "Código não localizado no catálogo principal.",
            "correspondentes": buscar_correspondentes(cod),
        })

    # 2. Pegar o CodOrigem e verificar TODAS as ocorrências dele
    codorigem = achou.iloc[0]["codorigem_norm"]
    todas = df_cat[df_cat["codorigem_norm"] == codorigem]

    # 3. Alguma ocorrência com estoque > 0?
    com_estoque = todas[todas["est_num"] > 0]

    if not com_estoque.empty:
        # Disponível — usar a linha de maior estoque
        linha = com_estoque.sort_values("est_num", ascending=False).iloc[0]
        return {
            "encontrado": True,
            "disponivel": True,
            "produto": montar_produto(linha, codigo),
        }
    else:
        # Todas zeradas — item indisponível, buscar correspondentes
        linha = todas.iloc[0]
        return {
            "encontrado": True,
            "disponivel": False,
            "produto": montar_produto(linha, codigo),
            "correspondentes": buscar_correspondentes(codorigem),
        }


# ------------------------------------------------------------
# Busca correspondentes com estoque > 0 (até 3)
# ------------------------------------------------------------
def buscar_correspondentes(codorigem):
    if df_corr is None:
        return []
    cod = str(codorigem).strip().upper()
    achou = df_corr[
        (df_corr["codorigem_norm"] == cod) &
        (df_corr["est_num"] > 0)
    ].sort_values("est_num", ascending=False).head(3)

    resultado = []
    for _, linha in achou.iterrows():
        ipi = linha.get("valoripi", "")
        try:
            ipi_num = float(str(ipi).replace(",", "."))
        except (ValueError, TypeError):
            ipi_num = 0
        resultado.append({
            "codigoDispetral": linha["codcorrespondente"],
            "codItem":         obter_coditem(linha["codcorrespondente"]),
            "descricao":       linha["descricao"],
            "precoVenda":      linha["precovenda"],
            "estoque":         int(linha["est_num"]),
            "valorIpi":        ipi if ipi_num > 0 else None,
        })
    return resultado


# ------------------------------------------------------------
# ENDPOINT DE BUSCA — cliente pesquisa por descrição/tipo
# Ex: "oleo 68", "lamina patrol", "filtro de ar 580"
# ------------------------------------------------------------
@app.get("/buscar")
def buscar_por_descricao(termo: str = Query(..., description="Texto digitado pelo cliente")):
    """
    Quebra o termo em palavras e exige que TODAS apareçam na descrição
    (ignorando acentos). Retorna até 5 produtos distintos COM estoque,
    do maior para o menor estoque.
    """
    # Palavras-conectivo que o cliente usa mas não ajudam na busca
    STOPWORDS = {"de", "da", "do", "das", "dos", "para", "pra", "com",
                 "e", "o", "a", "os", "as", "um", "uma", "no", "na",
                 "tem", "preciso", "quero", "queria", "voce", "vcs"}

    todas = _norm_texto(termo).split()
    # Mantém palavras úteis: remove conectivos, mas guarda números e termos >= 2 letras
    palavras = [p for p in todas if p not in STOPWORDS and (len(p) >= 2 or p.isdigit())]

    if not palavras:
        return {"encontrado": False, "resultados": []}

    mask = pd.Series([True] * len(df_cat), index=df_cat.index)
    for p in palavras:
        mask &= df_cat["desc_norm"].str.contains(re.escape(p), na=False)

    achou = df_cat[mask & (df_cat["est_num"] > 0)]

    # Um produto por CodOrigem (o de maior estoque), até 5
    achou = (
        achou.sort_values("est_num", ascending=False)
        .drop_duplicates("codorigem_norm")
        .head(5)
    )

    if achou.empty:
        return {"encontrado": False, "resultados": []}

    resultados = []
    for _, linha in achou.iterrows():
        resultados.append(montar_produto(linha, linha["codorigem"]))

    return {
        "encontrado": True,
        "quantidade": len(resultados),
        "resultados": resultados,
    }


# ------------------------------------------------------------
# Validação do endpoint (a Suri faz um GET para testar)
# ------------------------------------------------------------
@app.get("/")
def health():
    return {"status": "ok", "produtos": len(df_cat)}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
