"""
formatador.py (versão revisada)

Correções em relação ao original:
  1. Preâmbulo LaTeX: removido `\\usepackage[utf8]{utf8}` (pacote inexistente que
     abortava o pdflatex e impedia a geração de QUALQUER PDF); babel com `brazilian`.
  2. Regex de inciso: o texto do inciso era lido do grupo errado (group(4)).
  3. Artigos com milhar ("Art. 1.001") e ordinal "º" reconhecidos corretamente.
  4. Extração HTML: só quebra linha em elementos de bloco (<p>, <br>, ...).
  5. Texto revogado com `text-decoration: line-through` também é removido.
  6. Notas de alteração interpretadas (ação, norma, número, ano).
  7. Desempenho: Session com retry, PDF em bytes, diretório temporário auto-removido.

v2:
  8. Codificação: a página era decodificada por detecção automática, que às vezes
     escolhia windows-1250 ("Não" -> "Nao", "nº" -> "ns", "à" -> "r"). Agora: UTF-8
     estrito e, se falhar, windows-1252 (padrão do Planalto).
  9. "Art. 10 - O dia..." não é mais lido como artigo "10-O".
 10. Estrutura hierárquica: PARTE > LIVRO > TÍTULO > CAPÍTULO > SEÇÃO > SUBSEÇÃO
     reconhecidos e impressos como cabeçalhos; epígrafes ("Tempo do crime") ficam
     acima do artigo a que pertencem.
 11. Sumário clicável + marcadores (bookmarks) no PDF; cada diploma começa em nova
     página; cabeçalho da página mostra o diploma atual.
 12. Ordenação dos diplomas pela hierarquia normativa (CF > EC > LC > Códigos > Leis
     > Decretos).
"""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
import unicodedata
from datetime import datetime

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# ---------------------------------------------------------------------------
# Rede
# ---------------------------------------------------------------------------
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}
_SESSION: requests.Session | None = None


def _sessao() -> requests.Session:
    """Sessão HTTP reaproveitada (keep-alive) com retry exponencial."""
    global _SESSION
    if _SESSION is None:
        s = requests.Session()
        retry = Retry(total=3, backoff_factor=1.5,
                      status_forcelist=(429, 500, 502, 503, 504), allowed_methods=("GET",))
        s.mount("https://", HTTPAdapter(max_retries=retry))
        s.mount("http://", HTTPAdapter(max_retries=retry))
        s.headers.update(_HEADERS)
        _SESSION = s
    return _SESSION


DOMINIOS_PERMITIDOS = ("planalto.gov.br",)


def url_permitida(url: str) -> bool:
    """Evita que o servidor seja usado para buscar URLs arbitrárias (SSRF)."""
    m = re.match(r"^https?://([^/:]+)", url.strip(), re.IGNORECASE)
    if not m:
        return False
    host = m.group(1).lower()
    return any(host == d or host.endswith("." + d) for d in DOMINIOS_PERMITIDOS)


def decodificar_html(raw: bytes) -> str:
    """UTF-8 estrito; se falhar, windows-1252 (o Planalto usa um dos dois).

    Não usar detecção automática (chardet/UnicodeDammit): em páginas longas em
    português ela às vezes escolhe windows-1250, trocando ã->ă, º->ş, à->ŕ.
    """
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


_BLOCOS = ["p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr", "table",
           "blockquote", "center", "title"]


def html_para_texto(html: bytes | str) -> str:
    """Converte HTML do Planalto em texto com UMA linha por parágrafo."""
    if isinstance(html, bytes):
        html = decodificar_html(html)
    soup = BeautifulSoup(html, "html.parser")

    for elem in soup(["script", "style", "head"]):
        elem.decompose()

    # Texto revogado: <strike>, <s>, <del> e estilos line-through
    for elem in soup.find_all(["strike", "s", "del"]):
        elem.decompose()
    for elem in soup.find_all(style=re.compile(r"line-through", re.IGNORECASE)):
        elem.decompose()

    # Quebras de linha do CÓDIGO-FONTE (o HTML do Planalto é "hard-wrapped") são só
    # espaços; as quebras reais vêm de <br> e dos elementos de bloco abaixo.
    for s in soup.find_all(string=True):
        if "\n" in s or "\r" in s:
            s.replace_with(re.sub(r"[\r\n]+", " ", str(s)))

    for br in soup.find_all("br"):
        br.replace_with("\n")
    for bloco in soup.find_all(_BLOCOS):
        bloco.insert_before("\n")
        bloco.insert_after("\n")

    texto = unicodedata.normalize("NFC", soup.get_text())
    linhas = []
    for linha in texto.splitlines():
        linha = re.sub(r"[ \t\u00a0\u200b]+", " ", linha).strip()
        if linha:
            linhas.append(linha)
    return "\n".join(linhas)


def raspar_portal_planalto(url: str | list[str], timeout=(10, 60)) -> str:
    """Baixa e converte uma página do Planalto.

    `url` pode ser uma lista de URLs candidatas (ex.: versão "compilado" e original);
    a primeira que responder 200 é usada.
    """
    candidatas = [url] if isinstance(url, str) else list(url)
    ultimo_erro = "nenhuma URL informada"
    for u in candidatas:
        if not url_permitida(u):
            ultimo_erro = f"domínio não permitido: {u}"
            continue
        try:
            resp = _sessao().get(u, timeout=timeout)
            if resp.status_code != 200:
                ultimo_erro = f"HTTP {resp.status_code} em {u}"
                continue
            return html_para_texto(resp.content)
        except requests.RequestException as e:
            ultimo_erro = f"{type(e).__name__}: {e}"
    return f"Erro ao acessar a URL: {ultimo_erro}"


# ---------------------------------------------------------------------------
# Identificação e ordem hierárquica dos diplomas
# ---------------------------------------------------------------------------
REGEX_EPIGRAFE_NORMA = re.compile(
    r"^(CONSTITUIÇÃO|EMENDA CONSTITUCIONAL|LEI COMPLEMENTAR|DECRETO-LEI|DECRETO|"
    r"MEDIDA PROVISÓRIA|LEI)\s+(N[º°O]\.?\s*[\d\.]+.*?(?:DE\s+)?\d{4})", re.IGNORECASE)


def identificar_norma(texto: str) -> str | None:
    """Lê o cabeçalho da página ("LEI Nº 15.358, DE ... DE 2026") -> 'Lei nº 15.358, de ... de 2026'."""
    for linha in texto.split("\n", 40)[:40]:
        m = REGEX_EPIGRAFE_NORMA.match(linha.strip())
        if m:
            tipo = m.group(1).capitalize().replace("-lei", "-Lei")
            resto = re.sub(r"\bN[º°O]\.?\s*(?=\d)", "nº ", m.group(2), flags=re.IGNORECASE)
            resto = re.sub(r"\bDE\b", "de", resto)
            return f"{tipo} {resto.lower()}"
    return None


ORDEM_CODIGOS = [
    "código civil", "código de processo civil", "código penal", "código de processo penal",
    "código tributário nacional", "consolidação das leis do trabalho",
    "código de defesa do consumidor", "código eleitoral",
]


def _ano_e_numero(nome: str) -> tuple[int, float]:
    ano = 9999
    m = re.search(r"/(\d{4}|\d{2})\b", nome) or re.search(r"\bde\s+(\d{4})", nome, re.IGNORECASE) \
        or re.search(r"\((\d{4})\)", nome)
    if m:
        a = int(m.group(1))
        ano = a if a > 999 else (1900 + a if a >= 30 else 2000 + a)
    n = re.search(r"n[º°o]\.?\s*([\d\.]+)", nome, re.IGNORECASE)
    numero = float(n.group(1).replace(".", "") or 0) if n else 0.0
    return ano, numero


def chave_hierarquica(nome: str, texto: str = "") -> tuple:
    """Posição do diploma na pirâmide normativa (menor = mais alto).

    0 Constituição · 1 Emendas Constitucionais · 2 Leis Complementares (inclui o CTN,
    recepcionado como LC) · 3 Códigos/Consolidações · 4 Leis ordinárias, Decretos-Leis,
    Medidas Provisórias · 5 Decretos · 6 demais.
    """
    base = nome
    if texto and not re.search(r"(lei|decreto|constitui|código|emenda)", nome, re.IGNORECASE):
        base = identificar_norma(texto) or nome
    b = base.lower()
    ano, numero = _ano_e_numero(base)
    if "constituição" in b and "emenda" not in b:
        nivel, sub = 0, 0
    elif "emenda constitucional" in b:
        nivel, sub = 1, 0
    elif "lei complementar" in b or "tributário nacional" in b:
        nivel, sub = 2, 0
    elif b.startswith(("código", "consolidação")):
        nivel = 3
        sub = next((i for i, c in enumerate(ORDEM_CODIGOS) if b.startswith(c)), len(ORDEM_CODIGOS))
    elif re.search(r"\b(lei|decreto-lei|medida provisória|estatuto)\b", b):
        nivel, sub = 4, 0
    elif re.search(r"\bdecreto\b", b):
        nivel, sub = 5, 0
    else:
        nivel, sub = 6, 0
    return (nivel, sub, ano, numero, b)


def ordenar_por_hierarquia(fila: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return sorted(fila, key=lambda it: chave_hierarquica(it[0], it[1]))


# ---------------------------------------------------------------------------
# Parsing da estrutura legal
# ---------------------------------------------------------------------------
_ORD = r"(?:\s?[º°]|o\b)?"  # ordinal (º) — Planalto usa º, não ° (grau)
_SUFIXO = r"(?:-[A-Z]{1,2}\b)?"  # "121-A", "2º-B" (sem espaços: "Art. 10 - O dia" não é sufixo)

REGEX_ARTIGO = re.compile(
    rf"^(Art\.?\s*\d{{1,3}}(?:\.\d{{3}})*{_ORD}{_SUFIXO})\s*[\.\-–—]?\s*(.*)$")
REGEX_PARAGRAFO = re.compile(
    rf"^(§\s*\d+{_ORD}{_SUFIXO}|Parágrafo\s+único)\s*[\.\-–—]?\s*(.*)$", re.IGNORECASE)
_ROMANO = r"(?=[IVXLCDM])M{0,4}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})"
REGEX_INCISO = re.compile(rf"^({_ROMANO}{_SUFIXO})\s*[\-–—]\s*(.*)$")
REGEX_ALINEA = re.compile(r"^([a-z](?:-[A-Z])?)\)\s*(.*)$")

# Divisões: PARTE GERAL, LIVRO I, TÍTULO II, CAPÍTULO III-A, SEÇÃO I, SUBSEÇÃO II...
NIVEIS_ESTRUTURA = {"PARTE": 0, "LIVRO": 1, "TITULO": 2, "CAPITULO": 3, "SECAO": 4, "SUBSECAO": 5}
REGEX_ESTRUTURA = re.compile(
    r"^(?P<tipo>PARTE|LIVRO|T[ÍI]TULO|CAP[ÍI]TULO|SE[ÇC][ÃA]O|SUBSE[ÇC][ÃA]O)\s+"
    r"(?P<num>(?:[IVXLCDM]+(?:\s*-\s*[A-Z])?|[ÚU]NIC[OA]|PRELIMINAR|GERAL|ESPECIAL|COMPLEMENTAR)"
    r"(?:\s+[IVXLCDM]+)?)\b\.?\s*[-–—]?\s*(?P<titulo>.*)$"
)
REGEX_ADCT = re.compile(r"^ATO DAS DISPOSI[ÇC][ÕO]ES CONSTITUCIONAIS TRANSIT[ÓO]RIAS\b(.*)$")

# Notas de alteração: "(Redação dada pela Lei nº 15.358, de 2026)"
REGEX_NOTA = re.compile(
    r"\(\s*(?P<acao>Inclu[íi]d[oa]|Acrescid[oa]|Acrescentad[oa]|Inserid[oa]|"
    r"Reda[çc][ãa]o\s+dada|Revogad[oa]|Renumerad[oa]|Vide|Vig[êe]ncia|Produ[çc][ãa]o\s+de\s+efeitos)"
    r"[^()]*?(?P<norma>Lei\s+Complementar|Lei|Decreto-Lei|Decreto|Medida\s+Provis[óo]ria|"
    r"Emenda\s+Constitucional(?:\s+de\s+Revis[ãa]o)?)"
    r"\s*n[º°o\.]*\s*(?P<numero>[\d\.]+)[^()]*?(?:de\s+)?(?P<ano>(?:19|20)\d{2})\s*\)",
    re.IGNORECASE,
)
_RX_PARENTESES = re.compile(r"\([^()]*\)")


def extrair_alteracoes(texto: str) -> list[dict]:
    """Retorna as notas de alteração encontradas em um trecho de texto."""
    saida = []
    for m in REGEX_NOTA.finditer(texto):
        saida.append({
            # "Incluída"/"Revogada" -> "Incluído"/"Revogado" (agrupa na tabela)
            "acao": re.sub(r"^(Inclu[íi]d|Acrescid|Acrescentad|Inserid|Revogad|Renumerad)a$", r"\1o",
                          re.sub(r"\s+", " ", m.group("acao")).capitalize()),
            "norma": re.sub(r"\s+", " ", m.group("norma")),
            "numero": m.group("numero").rstrip("."),
            "ano": m.group("ano"),
        })
    return saida


def _sem_notas(texto: str) -> str:
    return re.sub(r"\s+", " ", _RX_PARENTESES.sub("", texto)).strip()


def _parece_rubrica(linha: str) -> bool:
    """Epígrafe/rubrica: 'Tempo do crime', 'Pena cumprida no estrangeiro (Redação...)'."""
    nucleo = _sem_notas(linha)
    return (
        0 < len(nucleo) <= 90
        and len(nucleo.split()) <= 12
        and nucleo[0].isupper()
        and not nucleo.endswith((".", ";", ":", ","))
        and not re.match(r"^(Pena|Parágrafo)\b", nucleo)
        and not nucleo.isupper()
    )


def _classificar(linha: str):
    if REGEX_ARTIGO.match(linha):
        return "ARTIGO"
    if REGEX_ESTRUTURA.match(linha) or REGEX_ADCT.match(linha):
        return "ESTRUTURA"
    if REGEX_PARAGRAFO.match(linha) or REGEX_INCISO.match(linha) or REGEX_ALINEA.match(linha):
        return "DISPOSITIVO"
    return "TEXTO"


def parse_texto_legal(texto_bruto: str) -> list[dict]:
    """Transforma o texto em artigos estruturados.

    Cada artigo: {'artigo': {nome, resto}, 'conteudo': [...], 'epigrafe': str,
                  'trilha': ((nivel, rotulo, titulo), ...)}  # TÍTULO/CAPÍTULO onde está
    """
    linhas = [l.strip() for l in texto_bruto.split("\n") if l.strip()]
    tipos = [_classificar(l) for l in linhas]
    artigos: list[dict] = []
    artigo_atual = None
    trilha: dict[int, tuple[str, str]] = {}
    epigrafe_pendente = ""

    i = 0
    while i < len(linhas):
        linha, tipo = linhas[i], tipos[i]
        prox_tipo = tipos[i + 1] if i + 1 < len(linhas) else None

        if tipo == "ESTRUTURA":
            m = REGEX_ESTRUTURA.match(linha)
            if m:
                nivel = NIVEIS_ESTRUTURA[unicodedata.normalize("NFKD", m.group("tipo"))
                                         .encode("ascii", "ignore").decode().upper()]
                rotulo = f"{m.group('tipo').upper()} {m.group('num')}"
                titulo = m.group("titulo")
            else:  # ADCT: fica no mesmo nível dos Títulos da CF
                nivel, rotulo, titulo = NIVEIS_ESTRUTURA["TITULO"], "ADCT", \
                    "Ato das Disposições Constitucionais Transitórias"
            # Título na linha seguinte ("TÍTULO II" / "DO CRIME")
            if not _sem_notas(titulo) and prox_tipo == "TEXTO" and len(linhas[i + 1]) <= 160:
                titulo = (linhas[i + 1] + " " + titulo).strip()
                i += 1
            trilha = {k: v for k, v in trilha.items() if k < nivel}
            trilha[nivel] = (rotulo, titulo)
            epigrafe_pendente = ""
            i += 1
            continue

        if tipo == "ARTIGO":
            m = REGEX_ARTIGO.match(linha)
            if artigo_atual:
                artigos.append(artigo_atual)
            artigo_atual = {
                "artigo": {"nome": m.group(1), "resto": m.group(2)},
                "conteudo": [],
                "epigrafe": epigrafe_pendente,
                "trilha": tuple((k, *trilha[k]) for k in sorted(trilha)),
            }
            epigrafe_pendente = ""
            i += 1
            continue

        if tipo == "TEXTO" and prox_tipo == "ARTIGO" and _parece_rubrica(linha):
            epigrafe_pendente = linha  # pertence ao PRÓXIMO artigo
            i += 1
            continue

        if artigo_atual is not None:
            if tipo == "DISPOSITIVO":
                for t, rx in (("PARAGRAFO", REGEX_PARAGRAFO), ("INCISO", REGEX_INCISO),
                              ("ALINEA", REGEX_ALINEA)):
                    m = rx.match(linha)
                    if m:
                        artigo_atual["conteudo"].append({"tipo": t, "nome": m.group(1), "resto": m.group(2)})
                        break
            else:
                t = "RUBRICA" if _parece_rubrica(linha) else "TEXTO"
                artigo_atual["conteudo"].append({"tipo": t, "nome": "", "resto": linha})
        i += 1

    if artigo_atual:
        artigos.append(artigo_atual)
    return artigos


# ---------------------------------------------------------------------------
# Filtro por ano / lei alteradora
# ---------------------------------------------------------------------------
def _normaliza_numero(n: str) -> str:
    return re.sub(r"\D", "", str(n))


def _item_alterado(texto: str, anos: set[str], leis: set[str]) -> bool:
    for alt in extrair_alteracoes(texto):
        if alt["acao"].lower().startswith(("vide", "vig", "produ")):
            continue  # meras remissões não são alteração de texto
        if anos and alt["ano"] not in anos:
            continue
        if leis and _normaliza_numero(alt["numero"]) not in leis:
            continue
        return True
    return False


_SOLTOS = ("TEXTO", "RUBRICA")


def filtrar_artigos(artigos: list[dict], anos_destaque=None, leis_alteradoras=None) -> list[dict]:
    """Mantém apenas os dispositivos alterados nos anos (e/ou pelas leis) escolhidos.

    `anos_destaque` contendo "VADE COMPLETO" devolve tudo.
    `leis_alteradoras`: ex. ["15.358"] para ver só o que essa lei mudou.
    """
    anos_destaque = anos_destaque or ["2024", "2025", "2026"]
    anos_up = {str(a).upper() for a in anos_destaque}
    if "VADE COMPLETO" in anos_up:
        return artigos
    anos = {a for a in anos_up if re.fullmatch(r"\d{4}", a)}
    leis = {_normaliza_numero(x) for x in (leis_alteradoras or []) if _normaliza_numero(x)}

    filtrados = []
    for art in artigos:
        caput = f"{art['artigo']['nome']} {art['artigo']['resto']}"
        conteudo = art["conteudo"]
        i_prim_estrut = next((i for i, c in enumerate(conteudo) if c["tipo"] not in _SOLTOS), len(conteudo))
        notas_caput = caput + " " + " ".join(c["resto"] for c in conteudo[:i_prim_estrut]
                                             if c["resto"].lstrip().startswith("("))
        caput_alterado = _item_alterado(notas_caput, anos, leis)
        epigrafe_alterada = _item_alterado(art.get("epigrafe", ""), anos, leis)

        if caput_alterado and re.search(r"Inclu|Acresc|Inserid", notas_caput, re.IGNORECASE):
            filtrados.append(art)  # artigo inteiramente novo -> mantém tudo
            continue

        manter: set[int] = set()
        pais = {"PARAGRAFO": -1, "INCISO": -1, "ALINEA": -1}
        ultimo = -1
        for i, c in enumerate(conteudo):
            t = c["tipo"]
            if t == "PARAGRAFO":
                pais = {"PARAGRAFO": i, "INCISO": -1, "ALINEA": -1}
            elif t == "INCISO":
                pais.update(INCISO=i, ALINEA=-1)
            elif t == "ALINEA":
                pais["ALINEA"] = i
            if t not in _SOLTOS:
                ultimo = i

            texto_c = f"{c['nome']} {c['resto']}"
            eh_pena = t == "TEXTO" and texto_c.strip().lower().startswith("pena")
            if _item_alterado(texto_c, anos, leis) or (caput_alterado and eh_pena):
                manter.add(i)
                if t in _SOLTOS and ultimo != -1:
                    manter.add(ultimo)
                manter.update(v for v in pais.values() if v != -1 and v <= i)

        if not (caput_alterado or epigrafe_alterada or manter):
            continue
        copia = dict(art)
        copia["conteudo"] = [c for i, c in enumerate(conteudo) if i in manter]
        copia["caput_alterado"] = caput_alterado
        filtrados.append(copia)
    return filtrados


def relatorio_alteracoes(fila_compilacao, anos_destaque=None, leis_alteradoras=None) -> list[dict]:
    """Tabela "o que mudou": uma linha por nota de alteração encontrada."""
    anos_up = {str(a).upper() for a in (anos_destaque or [])}
    todos = "VADE COMPLETO" in anos_up or not anos_up
    anos = {a for a in anos_up if re.fullmatch(r"\d{4}", a)}
    leis = {_normaliza_numero(x) for x in (leis_alteradoras or []) if _normaliza_numero(x)}

    linhas = []
    for nome_lei, texto in fila_compilacao:
        for art in parse_texto_legal(texto):
            par = inc = ""
            itens = [("CAPUT", art["artigo"]["nome"], art["artigo"]["resto"])] + \
                    [(c["tipo"], c["nome"], c["resto"]) for c in art["conteudo"]]
            for tipo, nome, resto in itens:
                if tipo == "PARAGRAFO":
                    par, inc = nome, ""
                elif tipo == "INCISO":
                    inc = nome
                local = art["artigo"]["nome"]
                if tipo in ("PARAGRAFO", "INCISO", "ALINEA"):
                    partes = [local, par] + ([inc] if tipo in ("INCISO", "ALINEA") else []) + \
                             ([nome + ")"] if tipo == "ALINEA" else [])
                    local = ", ".join(p for p in partes if p)
                for alt in extrair_alteracoes(resto):
                    if alt["acao"].lower().startswith(("vide", "vig", "produ")):
                        continue
                    if not todos and alt["ano"] not in anos:
                        continue
                    if leis and _normaliza_numero(alt["numero"]) not in leis:
                        continue
                    linhas.append({
                        "diploma": nome_lei,
                        "dispositivo": local,
                        "acao": alt["acao"],
                        "lei_alteradora": f"{alt['norma']} {alt['numero']}",
                        "ano": alt["ano"],
                    })
    return linhas


# ---------------------------------------------------------------------------
# LaTeX
# ---------------------------------------------------------------------------
_PERMITIDOS_FORA_LATIN1 = set("–—‘’“”…•€")


def sanitizar_unicode(texto: str) -> str:
    """Remove/aproxima caracteres que o pdflatex+inputenc não sabe compor."""
    texto = unicodedata.normalize("NFC", str(texto))
    saida = []
    for ch in texto:
        if ord(ch) < 256 or ch in _PERMITIDOS_FORA_LATIN1:
            saida.append(ch)
        else:
            saida.append(unicodedata.normalize("NFKD", ch).encode("ascii", "ignore").decode())
    return "".join(saida).replace("\u00a0", " ").replace("\u00ad", "")


_SUBST = {
    "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_",
    "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
    "\\": r"\textbackslash{}", "<": r"\textless{}", ">": r"\textgreater{}", "|": r"\textbar{}",
    '"': r"\textquotedbl{}",
}
_RX_ESC = re.compile("|".join(re.escape(k) for k in _SUBST))


def escapar_latex(texto) -> str:
    s = _RX_ESC.sub(lambda m: _SUBST[m.group(0)], sanitizar_unicode(texto))
    # "............" (texto omitido nas leis alteradoras) não quebra linha -> pontilhado elástico
    return re.sub(r"(?:\.\s?){5,}|…{2,}", r"\\dotfill{} ", s)


PREAMBULO = r"""\documentclass[10pt,a4paper]{article}
\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\usepackage{lmodern}
\usepackage[brazilian,shorthands=off]{babel}  % " não vira atalho (quebrava em "warrant")
\usepackage[margin=1.5cm,top=2cm,bottom=2cm]{geometry}
\usepackage{xcolor}
\usepackage{fancyhdr}
\usepackage{microtype}
\usepackage[hidelinks,unicode,bookmarksopen,bookmarksdepth=5]{hyperref}
\definecolor{primary}{HTML}{1E293B}
\definecolor{accent}{HTML}{2563EB}
\definecolor{bgbox}{HTML}{F8FAFC}
% Caixa do caput com \fcolorbox: ~8x mais rápido que tcolorbox com milhares de artigos
\newenvironment{caput}{\par\smallskip\noindent\begin{lrbox}{0}%
  \begin{minipage}{\dimexpr\linewidth-2\fboxsep-2\fboxrule\relax}}%
  {\end{minipage}\end{lrbox}\fcolorbox{accent}{bgbox}{\usebox{0}}\par\smallskip}
\newcommand{\inc}[2]{\par\noindent\hangindent=1.5em\hspace*{1em}\textbf{#1} -- #2}
\newcommand{\ali}[2]{\par\noindent\hangindent=2.5em\hspace*{2em}\textbf{#1)} #2}
\newcommand{\epigrafe}[1]{\par\smallskip\noindent{\itshape\bfseries\small #1}\par\nopagebreak}
\newcommand{\rubrica}[1]{\par\noindent{\itshape\small #1}}
% Diploma: nova página, título nas duas colunas, entrada no sumário e no cabeçalho
\newcommand{\diploma}[2]{\twocolumn[{\phantomsection\addcontentsline{toc}{section}{#2}%
  \centering{\Large\bfseries\color{primary} #1\par}\vspace{4pt}\hrule\vspace{10pt}}]%
  \markboth{#2}{#2}}
% Divisão interna (#1 nível do sumário, #2 rótulo, #3 título, #4 texto p/ sumário)
\newcommand{\divisao}[4]{\par\bigskip\penalty-200\phantomsection
  \addcontentsline{toc}{#1}{#4}%
  {\centering\bfseries\small\color{primary} #2\\ #3\par}\nopagebreak\medskip}
\setlength{\parindent}{0pt}
\setlength{\emergencystretch}{3em}  % evita "Overfull \hbox" nas colunas estreitas
\setcounter{tocdepth}{3}
\pagestyle{fancy}
\fancyhf{}
\lhead{\textcolor{gray}{\small Vade Mecum LegalTech}}
\rhead{\textcolor{gray}{\small\leftmark}}
\cfoot{\thepage}
\renewcommand{\headrulewidth}{0.4pt}
\begin{document}
"""

# nível relativo da divisão -> comando de sumário (o sumário mostra até subsubsection)
_TOC = ["subsection", "subsubsection", "paragraph", "subparagraph", "subparagraph", "subparagraph"]


def _capa_sumario(titulo: str, subtitulo: str) -> str:
    return (
        "\\thispagestyle{empty}\n\\begin{center}\n"
        f"{{\\Huge\\bfseries\\color{{primary}} {escapar_latex(titulo)}\\par}}\\vspace{{6pt}}\n"
        f"{{\\large {escapar_latex(subtitulo)}\\par}}\\vspace{{4pt}}\n"
        f"{{\\small Gerado em {datetime.now().strftime('%d/%m/%Y %H:%M')} "
        "a partir do Portal da Legislação (planalto.gov.br)\\par}\n"
        "\\end{center}\n\\vspace{10pt}\n"
        "\\renewcommand{\\contentsname}{Sumário}\n\\tableofcontents\n"
    )


def descrever_filtro(anos_destaque, leis_alteradoras=None) -> str:
    anos = [str(a) for a in anos_destaque or []]
    if any(a.upper() == "VADE COMPLETO" for a in anos):
        txt = "Texto integral vigente"
    else:
        nums = sorted(a for a in anos if a.isdigit())
        contiguos = len(nums) > 2 and [int(x) for x in nums] == list(range(int(nums[0]), int(nums[-1]) + 1))
        txt = "Alterações de " + (f"{nums[0]} a {nums[-1]}" if contiguos else ", ".join(nums))
    if leis_alteradoras:
        txt += " · somente Lei(s) " + ", ".join(leis_alteradoras)
    return txt


def gerar_codigo_latex(fila_compilacao, anos_destaque, leis_alteradoras=None,
                       sumario=True, titulo="Vade Mecum Atualizado") -> str:
    modo_completo = "VADE COMPLETO" in [str(a).upper() for a in anos_destaque]
    partes = [PREAMBULO]  # lista + join: evita O(n²) de `latex += ...`
    if sumario:
        partes.append(_capa_sumario(titulo, descrever_filtro(anos_destaque, leis_alteradoras)))

    for nome_lei, texto_bruto in fila_compilacao:
        nome_esc = escapar_latex(nome_lei)
        partes.append(f"\\diploma{{{nome_esc}}}{{{nome_esc}}}\n")
        artigos = filtrar_artigos(parse_texto_legal(texto_bruto), anos_destaque, leis_alteradoras)
        if not artigos:
            partes.append("\\textit{Nenhuma alteração encontrada para o filtro escolhido.}\\par\n")
            continue

        # Níveis de divisão presentes neste diploma -> nível relativo no sumário
        presentes = sorted({n for a in artigos for n, *_ in a.get("trilha", ())})
        rel = {n: i for i, n in enumerate(presentes)}
        impressa: tuple = ()

        for art in artigos:
            trilha = art.get("trilha", ())
            # imprime só as divisões que mudaram desde o último artigo impresso
            comum = 0
            while comum < min(len(trilha), len(impressa)) and trilha[comum] == impressa[comum]:
                comum += 1
            for nivel, rotulo, tit in trilha[comum:]:
                r, t = escapar_latex(rotulo), escapar_latex(tit)
                toc = escapar_latex(f"{rotulo} – {_sem_notas(tit)}" if _sem_notas(tit) else rotulo)
                partes.append(f"\\divisao{{{_TOC[rel[nivel]]}}}{{{r}}}{{{t}}}"
                              f"{{\\texorpdfstring{{{toc}}}{{{toc}}}}}\n")
            impressa = trilha

            if art.get("epigrafe"):
                partes.append(f"\\epigrafe{{{escapar_latex(art['epigrafe'])}}}\n")
            nome = escapar_latex(art["artigo"]["nome"])
            resto = escapar_latex(art["artigo"]["resto"])
            if modo_completo:
                partes.append(f"\\par\\textbf{{{nome}}} {resto}\n")
            else:
                partes.append(f"\\begin{{caput}}\\textbf{{{nome}}} {resto}\\end{{caput}}\n")

            for sub in art["conteudo"]:
                n = escapar_latex(sub.get("nome", ""))
                r = escapar_latex(sub.get("resto", ""))
                t = sub["tipo"]
                if t == "PARAGRAFO":
                    partes.append(f"\\par\\textbf{{{n}}} {r}\n")
                elif t == "INCISO":
                    partes.append(f"\\inc{{{n}}}{{{r}}}\n")
                elif t == "ALINEA":
                    partes.append(f"\\ali{{{n}}}{{{r}}}\n")
                elif t == "RUBRICA":
                    partes.append(f"\\rubrica{{{r}}}\n")
                else:
                    partes.append(f"\\par {r}\n")
            partes.append("\\par\\vspace{0.2cm}\n")

    partes.append("\\end{document}\n")
    return "".join(partes)


def compilar_pdf(fila_compilacao, nome_base="VadeMecum_Minerado", anos_destaque=None,
                 leis_alteradoras=None, timeout=300, sumario=True, ordenar=True,
                 titulo="Vade Mecum Atualizado"):
    """Compila e devolve ("sucesso", bytes_do_pdf) ou ("erro", log).

    Com sumário, o pdflatex roda 2 vezes (a 1ª grava o .toc, a 2ª o imprime).
    """
    anos_destaque = anos_destaque or ["VADE COMPLETO"]
    if ordenar:
        fila_compilacao = ordenar_por_hierarquia(fila_compilacao)
    codigo_tex = gerar_codigo_latex(fila_compilacao, anos_destaque, leis_alteradoras,
                                    sumario=sumario, titulo=titulo)

    with tempfile.TemporaryDirectory() as tmp:  # removido automaticamente
        caminho_tex = os.path.join(tmp, f"{nome_base}.tex")
        caminho_pdf = os.path.join(tmp, f"{nome_base}.pdf")
        with open(caminho_tex, "w", encoding="utf-8") as f:
            f.write(codigo_tex)
        cmd = ["pdflatex", "-interaction=nonstopmode", "-halt-on-error",
               "-output-directory", tmp, caminho_tex]
        try:
            for _ in range(2 if sumario else 1):
                proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace",
                                      timeout=timeout, cwd=tmp)
                if proc.returncode != 0:
                    break
        except FileNotFoundError:
            return "erro", "pdflatex não encontrado. Instale o TeX Live/MiKTeX e coloque-o no PATH."
        except subprocess.TimeoutExpired:
            return "erro", (f"pdflatex excedeu {timeout}s. Selecione menos diplomas ou use o "
                            "filtro por ano em vez de VADE COMPLETO.")
        if proc.returncode == 0 and os.path.exists(caminho_pdf):
            with open(caminho_pdf, "rb") as f:
                return "sucesso", f.read()
        return "erro", proc.stdout[-6000:] + "\n" + proc.stderr[-2000:]
