import re
import unicodedata
from io import BytesIO
from pathlib import Path

import pandas as pd
import pdfplumber
import streamlit as st

#parte de senhas
import hmac

st.set_page_config(
    page_title="Controle de Semijoias",
    page_icon="💎",
    layout="wide"
)


def carregar_css():
    caminho_css = Path(__file__).parent / "frontend" / "estilo.css"

    if not caminho_css.exists():
        return

    with open(caminho_css, encoding="utf-8") as arquivo:
        css = arquivo.read()

    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)


carregar_css()

st.markdown("""
    <div class="cabecalho-rosalia">
        <h1>ROSALIA</h1>
        <div class="subtitulo-marca">SEMIJÓIAS</div>
        <div class="linha-dourada"></div>
        <p>Sistema de recebimento e conferência de mercadorias</p>
    </div>
""", unsafe_allow_html=True)

def verificar_senha():
    """Mostra a tela de login e libera o app só com a senha correta."""
    if st.session_state.get("autenticado"):
        return True

    st.subheader("Acesso restrito")

    with st.form("login"):
        senha = st.text_input("Senha", type="password")
        entrou = st.form_submit_button("Entrar")

    if entrou:
        senha_correta = st.secrets.get("SENHA_APP", "")

        if senha_correta and hmac.compare_digest(
            senha.encode("utf-8"), senha_correta.encode("utf-8")
        ):
            st.session_state["autenticado"] = True
            st.rerun()
        else:
            st.error("Senha incorreta.")

    return False


if not verificar_senha():
    st.stop()

with st.sidebar:
    if st.button("Sair"):
        st.session_state["autenticado"] = False
        st.rerun()
        
# ======================================================================
# CONFIGURAÇÕES (para ampliar o sistema, edite principalmente aqui)
# ======================================================================

COLUNAS = [
    "arquivo_origem", "formato_leitura", "codigo_romaneio", "nome",
    "categoria", "fornecedor", "cor", "tamanho", "referencia",
    "peso_unitario_g", "peso_total_g", "quantidade", "preco_bruto",
    "preco_banho", "custo_unitario", "valor_aproximado", "preco_venda",
    "problemas",
]

# nome exibido -> variações aceitas (sem acento, minúsculas)
CATEGORIAS = {
    "Pulseiras": ["pulseira", "pulseiras"],
    "Colares": ["colar", "colares"],
    "Brincos": ["brinco", "brincos"],
    "Anéis": ["anel", "aneis"],
    "Pingentes": ["pingente", "pingentes"],
    "Correntes": ["corrente", "correntes"],
    "Conjuntos": ["conjunto", "conjuntos"],
    "Tornozeleiras": ["tornozeleira", "tornozeleiras"],
    "Argolas": ["argola", "argolas"],
    "Piercings": ["piercing", "piercings"],
}

# Sinônimos de cabeçalho de coluna (para PDFs com tabelas).
# Ordem importa: campos mais específicos primeiro.
SINONIMOS_COLUNAS = {
    "peso_total_g": ["peso total", "peso tot"],
    "peso_unitario_g": ["peso un", "peso unit", "peso unitario", "peso"],
    "preco_banho": ["preco banho", "valor banho", "banho"],
    "preco_bruto": ["preco bruto", "valor bruto", "bruto", "preco unit",
                    "valor unit", "vl unit", "unitario", "preco", "valor"],
    "valor_aproximado": ["valor total", "vl total", "total", "aproximado"],
    "quantidade": ["quantidade", "qtde", "qtd", "qde", "qt"],
    "codigo_romaneio": ["codigo", "cod", "sku"],
    "referencia": ["referencia", "ref"],
    "nome": ["descricao", "produto", "mercadoria", "nome", "item"],
    "cor": ["cor"],
    "tamanho": ["tamanho", "tam"],
    "categoria": ["categoria", "grupo", "tipo"],
}


# ======================================================================
# FUNÇÕES AUXILIARES
# ======================================================================

def normalizar(texto):
    """Minúsculas, sem acentos e sem pontuação."""
    texto = unicodedata.normalize("NFKD", texto or "")
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = re.sub(r"[^a-z0-9 ]+", " ", texto.lower())
    return " ".join(texto.split())


def converter_valor(valor):
    """Converte '1.234,56', '10,18' ou '10.18' em número. Retorna None se inválido."""
    if valor is None:
        return None

    valor = str(valor).replace("R$", "").strip()
    achado = re.search(r"\d[\d.,]*", valor)

    if not achado:
        return None

    valor = achado.group(0).rstrip(".,")

    if "," in valor:
        valor = valor.replace(".", "").replace(",", ".")
    elif valor.count(".") > 1:
        valor = valor.replace(".", "")

    try:
        return float(valor)
    except ValueError:
        return None


def formatar_moeda(valor):
    texto = f"R$ {valor:,.2f}"
    return texto.replace(",", "X").replace(".", ",").replace("X", ".")


def novo_produto(**campos):
    """Cria um produto com todas as colunas padrão."""
    produto = {coluna: None for coluna in COLUNAS}
    for texto in ("nome", "categoria", "fornecedor", "cor", "tamanho",
                  "referencia", "codigo_romaneio", "problemas"):
        produto[texto] = ""
    produto.update(campos)

    bruto = produto["preco_bruto"]
    banho = produto["preco_banho"]

    if produto["custo_unitario"] is None and bruto is not None:
        produto["custo_unitario"] = bruto + (banho or 0)

    return produto


def validar_produto(produto):
    problemas = []

    if not produto["nome"]:
        problemas.append("Nome não identificado")
    if not produto["quantidade"]:
        problemas.append("Quantidade não identificada")
    if produto["preco_bruto"] is None:
        problemas.append("Preço não identificado")
    if not produto["codigo_romaneio"]:
        problemas.append("Código não identificado")

    produto["problemas"] = "; ".join(problemas)
    return produto


def detectar_categoria_linha(linha):
    """Se a linha for só o nome de uma categoria, devolve a categoria."""
    n = normalizar(linha)

    if not n:
        return None

    for nome, variacoes in CATEGORIAS.items():
        if n in variacoes:
            return nome

    return None


def detectar_fornecedor(texto):
    achado = re.search(r"Fornecedor:\s*([^\n]+)", texto, re.IGNORECASE)

    if achado:
        nome = achado.group(1).strip()
        nome = re.split(r"\s{2,}|\s+(?:CNPJ|CPF|Data|Pedido|NF)\b", nome)[0]
        if nome:
            return nome.upper()

    return "Não identificado"


# ======================================================================
# LEITURA DO PDF
# ======================================================================

def extrair_pdf(arquivo):
    """Extrai o texto e as tabelas de todas as páginas."""
    textos = []
    tabelas = []

    arquivo.seek(0)

    with pdfplumber.open(arquivo) as pdf:
        for pagina in pdf.pages:
            texto = pagina.extract_text()

            if texto:
                textos.append(texto)

            try:
                for tabela in pagina.extract_tables():
                    if tabela:
                        tabelas.append(tabela)
            except Exception:
                pass

    return "\n".join(textos), tabelas


# ======================================================================
# LEITOR 1: formato REBANHO (blocos por categoria)
# ======================================================================

def marcadores_categoria(texto):
    marcadores = []

    for linha in re.finditer(r"^.*$", texto, re.MULTILINE):
        categoria = detectar_categoria_linha(linha.group(0))
        if categoria:
            marcadores.append((categoria, linha.start(), linha.end()))

    return marcadores


def detectar_rebanho(texto, tabelas):
    maiusculo = texto.upper()

    if "REBANHO" in maiusculo:
        return 100

    if "PESO UN" in maiusculo and marcadores_categoria(texto):
        return 50

    return 0


def ler_rebanho(texto, tabelas):
    produtos = []
    marcadores = marcadores_categoria(texto)

    for i, (categoria, _, inicio) in enumerate(marcadores):
        fim = marcadores[i + 1][1] if i + 1 < len(marcadores) else len(texto)
        bloco = texto[inicio:fim]

        codigo_match = re.search(r"\b([A-Z]{2}\d{3,})\b", bloco)

        if not codigo_match:
            continue

        codigo = codigo_match.group(1)

        pesos = re.findall(r"(\d+[,.]\d+)\s*g", bloco, re.IGNORECASE)

        quantidade_match = re.search(
            r"\d+[,.]\d+\s*g\s+\d+[,.]\d+\s*g\s+(\d+)\s+R\$",
            bloco, re.IGNORECASE
        )

        valores = re.findall(r"R\$\s*([\d.]+,\d{2})", bloco)

        cor_match = re.search(
            r"Cor:\s*(.*?)\s+(?=\d+[,.]\d+\s*g)", bloco, re.IGNORECASE
        )
        tamanho_match = re.search(r"Tamanho:\s*([^\n]+)", bloco)
        referencia_match = re.search(r"Ref\.:\s*([^\n]+)", bloco)

        linhas_nome = []

        for linha in bloco.splitlines():
            if "Observações:" in linha:
                break

            if any(item in linha for item in [
                "ROMANEIO DE MERCADORIAS", "Documento fictício",
                "Fornecedor:", "Peso UN", "Itens:", "S E M I J O I A S"
            ]):
                continue

            linha = re.sub(r"\bFOTO\b", "", linha, flags=re.IGNORECASE)
            linha = re.sub(r"\b" + re.escape(codigo) + r"\b", "", linha)
            linha = re.sub(r"\bREBANHO\b", "", linha)
            linha = re.sub(r"Cor:\s*[A-Za-zÀ-ÿ]+", "", linha, flags=re.IGNORECASE)
            linha = re.sub(r"Tamanho:.*", "", linha, flags=re.IGNORECASE)
            linha = re.sub(r"Ref\.:.*", "", linha, flags=re.IGNORECASE)
            linha = re.sub(r"\d+[,.]\d+\s*g", "", linha, flags=re.IGNORECASE)
            linha = re.sub(r"R\$\s*[\d.]+,\d{2}", "", linha)
            linha = re.sub(r"\b\d+\s*$", "", linha)
            linha = " ".join(linha.split()).strip()

            if linha:
                linhas_nome.append(linha)

        produto = novo_produto(
            codigo_romaneio=codigo,
            nome=" ".join(linhas_nome).strip(),
            categoria=categoria,
            fornecedor="REBANHO",
            cor=cor_match.group(1).strip() if cor_match else "",
            tamanho=tamanho_match.group(1).strip() if tamanho_match else "",
            referencia=referencia_match.group(1).strip() if referencia_match else "",
            peso_unitario_g=converter_valor(pesos[0]) if len(pesos) >= 1 else None,
            peso_total_g=converter_valor(pesos[1]) if len(pesos) >= 2 else None,
            quantidade=int(quantidade_match.group(1)) if quantidade_match else None,
            preco_bruto=converter_valor(valores[0]) if len(valores) >= 1 else None,
            preco_banho=converter_valor(valores[1]) if len(valores) >= 2 else None,
            valor_aproximado=converter_valor(valores[2]) if len(valores) >= 3 else None,
        )

        if len(valores) < 2:
            produto["problemas"] = "Valores incompletos"

        produtos.append(validar_produto_rebanho(produto, len(valores)))

    return produtos


def validar_produto_rebanho(produto, qtd_valores):
    """Mesmas validações do código original."""
    problemas = []

    if not produto["nome"]:
        problemas.append("Nome não identificado")
    if not produto["quantidade"]:
        problemas.append("Quantidade não identificada")
    if qtd_valores < 2:
        problemas.append("Valores incompletos")

    produto["problemas"] = "; ".join(problemas)
    return produto


# ======================================================================
# LEITOR 2: PDFs com tabelas (colunas reconhecidas por sinônimos)
# ======================================================================

def mapear_cabecalho(celulas):
    """Descobre qual coluna é qual. Retorna {campo: índice}."""
    candidatos = []

    for indice, celula in enumerate(celulas):
        n = normalizar(celula)

        if not n:
            continue

        for campo, sinonimos in SINONIMOS_COLUNAS.items():
            for sinonimo in sinonimos:
                if n == sinonimo:
                    candidatos.append((2, len(sinonimo), campo, indice))
                elif len(sinonimo) >= 4 and sinonimo in n:
                    candidatos.append((1, len(sinonimo), campo, indice))

    candidatos.sort(reverse=True)

    mapa = {}
    colunas_usadas = set()

    for _, _, campo, indice in candidatos:
        if campo not in mapa and indice not in colunas_usadas:
            mapa[campo] = indice
            colunas_usadas.add(indice)

    return mapa


def limpar_celulas(linha):
    return [(c or "").replace("\n", " ").strip() for c in linha]


def detectar_tabelas(texto, tabelas):
    for tabela in tabelas:
        for linha in tabela[:3]:
            if len(mapear_cabecalho(limpar_celulas(linha))) >= 3:
                return 80

    return 0


def ler_tabelas(texto, tabelas):
    produtos = []
    mapa = None
    categoria_atual = ""

    for tabela in tabelas:
        for linha in tabela:
            celulas = limpar_celulas(linha)

            novo_mapa = mapear_cabecalho(celulas)
            if len(novo_mapa) >= 3:
                mapa = novo_mapa
                continue

            if not mapa or not any(celulas):
                continue

            def pegar(campo):
                i = mapa.get(campo)
                return celulas[i] if i is not None and i < len(celulas) else ""

            nome = pegar("nome")
            codigo = pegar("codigo_romaneio")

            # linha que é só uma categoria ("PULSEIRAS")
            so_texto = " ".join(c for c in celulas if c)
            categoria_linha = detectar_categoria_linha(so_texto)
            if categoria_linha:
                categoria_atual = categoria_linha
                continue

            if not nome and not codigo:
                continue

            if re.match(r"\s*(sub)?total\b", normalizar(nome or codigo)):
                continue

            quantidade = converter_valor(pegar("quantidade"))

            produto = novo_produto(
                codigo_romaneio=codigo,
                nome=nome,
                categoria=pegar("categoria") or categoria_atual,
                cor=pegar("cor"),
                tamanho=pegar("tamanho"),
                referencia=pegar("referencia"),
                peso_unitario_g=converter_valor(pegar("peso_unitario_g")),
                peso_total_g=converter_valor(pegar("peso_total_g")),
                quantidade=int(quantidade) if quantidade else None,
                preco_bruto=converter_valor(pegar("preco_bruto")),
                preco_banho=converter_valor(pegar("preco_banho")),
                valor_aproximado=converter_valor(pegar("valor_aproximado")),
            )

            produtos.append(validar_produto(produto))

    return produtos


# ======================================================================
# LEITOR 3: genérico por linhas de texto (último recurso)
# ======================================================================

REGEX_VALOR = re.compile(r"R\$\s*([\d.]+,\d{2})")
REGEX_PESO = re.compile(r"(\d+[,.]\d+)\s*g\b", re.IGNORECASE)
REGEX_CODIGO = re.compile(r"\b([A-Z]{1,4}[-.]?\d{3,}|\d{4,})\b")
REGEX_QUANTIDADE = re.compile(
    r"(?<![\d,.])(\d{1,4})\s*(?:un\.?|und\.?|pcs?|pç|pçs)?\s*(?=R\$)",
    re.IGNORECASE
)


def detectar_linhas(texto, tabelas):
    return 10  # sempre disponível como último recurso


def ler_linhas(texto, tabelas):
    produtos = []
    categoria = ""

    for linha in texto.splitlines():
        linha = linha.strip()

        if not linha:
            continue

        categoria_linha = detectar_categoria_linha(linha)
        if categoria_linha:
            categoria = categoria_linha
            continue

        valores = REGEX_VALOR.findall(linha)

        if not valores:
            continue

        codigo_match = REGEX_CODIGO.search(linha)

        if re.search(r"\b(sub)?total|frete|desconto\b", linha, re.IGNORECASE) \
                and not codigo_match:
            continue

        pesos = REGEX_PESO.findall(linha)
        quantidade_match = REGEX_QUANTIDADE.search(linha)
        cor_match = re.search(r"Cor:\s*([A-Za-zÀ-ÿ]+)", linha, re.IGNORECASE)
        tamanho_match = re.search(r"Tamanho:\s*(\S+)", linha, re.IGNORECASE)
        ref_match = re.search(r"Ref\.?:\s*(\S+)", linha, re.IGNORECASE)

        nome = linha
        if codigo_match:
            nome = nome.replace(codigo_match.group(1), "", 1)
        nome = REGEX_VALOR.sub("", nome)
        nome = REGEX_PESO.sub("", nome)
        nome = REGEX_QUANTIDADE.sub("", nome)
        nome = re.sub(r"(Cor|Tamanho|Ref\.?):\s*\S+", "", nome, flags=re.IGNORECASE)
        nome = re.sub(r"R\$", "", nome)
        nome = " ".join(nome.split()).strip(" -–|")

        produto = novo_produto(
            codigo_romaneio=codigo_match.group(1) if codigo_match else "",
            nome=nome,
            categoria=categoria,
            cor=cor_match.group(1) if cor_match else "",
            tamanho=tamanho_match.group(1) if tamanho_match else "",
            referencia=ref_match.group(1) if ref_match else "",
            peso_unitario_g=converter_valor(pesos[0]) if len(pesos) >= 1 else None,
            peso_total_g=converter_valor(pesos[1]) if len(pesos) >= 2 else None,
            quantidade=int(quantidade_match.group(1)) if quantidade_match else None,
            preco_bruto=converter_valor(valores[0]),
            preco_banho=converter_valor(valores[1]) if len(valores) >= 2 else None,
            valor_aproximado=converter_valor(valores[2]) if len(valores) >= 3 else None,
        )

        produtos.append(validar_produto(produto))

    return produtos


# ======================================================================
# REGISTRO DE LEITORES
# Para suportar um novo fornecedor: crie detectar_x / ler_x e adicione aqui.
# ======================================================================

LEITORES = [
    {"nome": "Rebanho (blocos por categoria)",
     "detectar": detectar_rebanho, "ler": ler_rebanho},
    {"nome": "Tabela com colunas",
     "detectar": detectar_tabelas, "ler": ler_tabelas},
    {"nome": "Genérico (linhas de texto)",
     "detectar": detectar_linhas, "ler": ler_linhas},
]


def processar_romaneio(nome_arquivo, texto, tabelas, formato_forcado=None):
    """Escolhe o leitor (automático ou forçado) e devolve (DataFrame, leitor usado)."""
    if formato_forcado:
        ordem = [l for l in LEITORES if l["nome"] == formato_forcado]
    else:
        pontuados = [(l["detectar"](texto, tabelas), l) for l in LEITORES]
        pontuados = [(p, l) for p, l in pontuados if p > 0]
        pontuados.sort(key=lambda x: x[0], reverse=True)
        ordem = [l for _, l in pontuados]

    fornecedor_detectado = detectar_fornecedor(texto)

    for leitor in ordem:
        produtos = leitor["ler"](texto, tabelas)

        if not produtos:
            continue

        for produto in produtos:
            produto["arquivo_origem"] = nome_arquivo
            produto["formato_leitura"] = leitor["nome"]
            if not produto["fornecedor"]:
                produto["fornecedor"] = fornecedor_detectado

        return pd.DataFrame(produtos, columns=COLUNAS), leitor["nome"]

    return pd.DataFrame(columns=COLUNAS), None


# ======================================================================
# EXPORTAÇÃO
# ======================================================================

def resumo_por_fornecedor(df):
    base = df.copy()
    base["quantidade"] = pd.to_numeric(base["quantidade"], errors="coerce").fillna(0)
    base["preco_bruto"] = pd.to_numeric(base["preco_bruto"], errors="coerce").fillna(0)
    base["preco_banho"] = pd.to_numeric(base["preco_banho"], errors="coerce").fillna(0)

    resumo = base.groupby("fornecedor", as_index=False).agg(
        produtos=("nome", "count"),
        unidades=("quantidade", "sum"),
        total_bruto=("preco_bruto", "sum"),
        total_banho=("preco_banho", "sum"),
    )
    resumo["total_custo"] = resumo["total_bruto"] + resumo["total_banho"]
    return resumo


def gerar_excel(df):
    arquivo_excel = BytesIO()

    with pd.ExcelWriter(arquivo_excel, engine="openpyxl") as escritor:
        df.to_excel(escritor, index=False, sheet_name="Produtos")
        resumo_por_fornecedor(df).to_excel(
            escritor, index=False, sheet_name="Resumo por fornecedor"
        )

    arquivo_excel.seek(0)
    return arquivo_excel.getvalue()


# ======================================================================
# INTERFACE
# ======================================================================

with st.sidebar:
    st.subheader("Configurações de leitura")
    opcao_formato = st.selectbox(
        "Formato do romaneio",
        ["Automático"] + [l["nome"] for l in LEITORES],
        help="No modo automático, cada PDF é analisado e recebe o leitor "
             "mais adequado. Use um formato específico só se a detecção errar."
    )

formato_forcado = None if opcao_formato == "Automático" else opcao_formato

arquivos = st.file_uploader(
    "Selecione um ou mais PDFs de romaneio",
    type=["pdf"],
    accept_multiple_files=True
)

if arquivos:

    todos = []
    resumo_arquivos = []
    textos_extraidos = {}

    for arquivo in arquivos:

        try:
            with st.spinner(f"Lendo {arquivo.name}..."):
                texto, tabelas = extrair_pdf(arquivo)

            if not texto.strip():
                resumo_arquivos.append({
                    "arquivo": arquivo.name, "formato": "-", "produtos": 0,
                    "unidades": 0,
                    "situação": "Sem texto (PDF pode ser imagem)"
                })
                continue

            textos_extraidos[arquivo.name] = texto

            df_arquivo, leitor_usado = processar_romaneio(
                arquivo.name, texto, tabelas, formato_forcado
            )

            if df_arquivo.empty:
                resumo_arquivos.append({
                    "arquivo": arquivo.name, "formato": leitor_usado or "-",
                    "produtos": 0, "unidades": 0,
                    "situação": "Nenhum produto identificado"
                })
                continue

            todos.append(df_arquivo)
            resumo_arquivos.append({
                "arquivo": arquivo.name,
                "formato": leitor_usado,
                "produtos": len(df_arquivo),
                "unidades": int(pd.to_numeric(
                    df_arquivo["quantidade"], errors="coerce"
                ).fillna(0).sum()),
                "situação": "OK"
            })

        except Exception as erro:
            resumo_arquivos.append({
                "arquivo": arquivo.name, "formato": "-", "produtos": 0,
                "unidades": 0, "situação": f"Erro: {erro}"
            })

    st.subheader("Arquivos processados")
    st.dataframe(
        pd.DataFrame(resumo_arquivos),
        use_container_width=True,
        hide_index=True
    )

    if textos_extraidos:
        with st.expander("Visualizar texto extraído"):
            escolhido = st.selectbox("Arquivo", list(textos_extraidos.keys()))
            st.text(textos_extraidos[escolhido])

    if todos:

        df = pd.concat(todos, ignore_index=True)

        # INDICADORES
        unidades = pd.to_numeric(df["quantidade"], errors="coerce").fillna(0).sum()
        total_bruto = pd.to_numeric(df["preco_bruto"], errors="coerce").fillna(0).sum()
        total_banho = pd.to_numeric(df["preco_banho"], errors="coerce").fillna(0).sum()
        total_custo = total_bruto + total_banho

        col1, col2, col3 = st.columns(3)
        col1.metric("Produtos identificados", len(df))
        col2.metric("Unidades recebidas", int(unidades))
        col3.metric("Custo total", formatar_moeda(total_custo))

        col4, col5, col6 = st.columns(3)
        col4.metric("Total do preço bruto", formatar_moeda(total_bruto))
        col5.metric("Total do preço do banho", formatar_moeda(total_banho))
        col6.metric("Produtos com problemas", int((df["problemas"] != "").sum()))

        st.divider()

        # RESUMO POR FORNECEDOR
        st.subheader("Resumo por fornecedor")
        resumo = resumo_por_fornecedor(df)
        for coluna in ("total_bruto", "total_banho", "total_custo"):
            resumo[coluna] = resumo[coluna].apply(formatar_moeda)
        st.dataframe(resumo, use_container_width=True, hide_index=True)

        # TABELA DE PRODUTOS
        st.subheader("Produtos identificados")

        filtro1, filtro2 = st.columns(2)

        with filtro1:
            fornecedores = sorted(df["fornecedor"].unique())
            fornecedores_sel = st.multiselect(
                "Fornecedor", fornecedores, default=fornecedores
            )

        with filtro2:
            so_problemas = st.checkbox("Mostrar apenas produtos com problemas")

        df_filtrado = df[df["fornecedor"].isin(fornecedores_sel)]

        if so_problemas:
            df_filtrado = df_filtrado[df_filtrado["problemas"] != ""]

        st.dataframe(df_filtrado, use_container_width=True, hide_index=True)

        # EXPORTAÇÃO
        st.download_button(
            label="Baixar Excel",
            data=gerar_excel(df_filtrado),
            file_name="produtos_semijoias.xlsx",
            mime=(
                "application/vnd.openxmlformats-officedocument."
                "spreadsheetml.sheet"
            )
        )