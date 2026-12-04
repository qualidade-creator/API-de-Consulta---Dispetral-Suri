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
        "codigoPesquisado": codigo_pesquisado,
        "descricao":        linha["descricao"],
        "precoVenda":       linha["precovenda"],
        "estoque":          int(linha["est_num"]),
        "valorIpi":         ipi if ipi_num > 0 else None,
    }


# ------------------------------------------------------------
# ENDPOINT PRINCIPAL — consulta um produto por código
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
            "descricao":       linha["descricao"],
            "precoVenda":      linha["precovenda"],
            "estoque":         int(linha["est_num"]),
            "valorIpi":        ipi if ipi_num > 0 else None,
        })
    return resultado


# ------------------------------------------------------------
# Validação do endpoint (a Suri faz um GET para testar)
# ------------------------------------------------------------
@app.get("/")
def health():
    return {"status": "ok", "produtos": len(df_cat)}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
