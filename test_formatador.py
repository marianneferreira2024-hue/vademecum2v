"""Testes do formatador revisado. Rodar com:  python -m pytest -q test_formatador.py"""
import shutil

import pytest

import formatador as f

# HTML no estilo do Planalto: links e spans inline dentro do <p>, texto revogado riscado
HTML = """<html><head><meta http-equiv="Content-Type" content="text/html; charset=windows-1252"></head><body>
<p>DECRETO-LEI N\xba 2.848, DE 7 DE DEZEMBRO DE 1940</p>
<p><strike>Art. 120 - Texto antigo revogado.</strike></p>
<p>Art. 121. Matar algu\xe9m:</p>
<p>Pena - reclus\xe3o, de seis a vinte anos.</p>
<p>\xa7 2\xba Se o homic\xeddio \xe9 cometido:</p>
<p>I - mediante paga ou promessa de recompensa; <a href="x">(Reda\xe7\xe3o dada pela
 <span>Lei n\xba 15.358, de 2026</span>)</a></p>
<p><span style="text-decoration: line-through">II - texto riscado</span></p>
<p>II - por motivo f\xfatil;</p>
<p>a) al\xednea qualquer (Inclu\xeddo pela Lei n\xba 13.964, de 2019)</p>
<p>Art. 1.001. As obriga\xe7\xf5es dos s\xf3cios come\xe7am imediatamente.</p>
<p>Art. 2\xba-A. Artigo novo. (Inclu\xeddo pela Lei n\xba 14.999, de 2025)</p>
<p>Par\xe1grafo \xfanico. Par\xe1grafo do artigo novo.</p>
</body></html>""".encode("cp1252")


@pytest.fixture(scope="module")
def texto():
    return f.html_para_texto(HTML)


def test_html_nao_quebra_tags_inline_e_remove_riscado(texto):
    assert "I - mediante paga ou promessa de recompensa; (Redação dada pela Lei nº 15.358, de 2026)" in texto
    assert "revogado" not in texto
    assert "texto riscado" not in texto


def test_parse(texto):
    arts = {a["artigo"]["nome"]: a for a in f.parse_texto_legal(texto)}
    assert set(arts) == {"Art. 121", "Art. 1.001", "Art. 2º-A"}
    cont = arts["Art. 121"]["conteudo"]
    assert cont[1] == {"tipo": "PARAGRAFO", "nome": "§ 2º", "resto": "Se o homicídio é cometido:"}
    assert cont[2]["tipo"] == "INCISO" and cont[2]["resto"].startswith("mediante paga")


def test_filtro_por_ano_e_por_lei(texto):
    arts = f.parse_texto_legal(texto)
    r = f.filtrar_artigos(arts, ["2026"])
    assert [a["artigo"]["nome"] for a in r] == ["Art. 121"]
    assert [c["nome"] for c in r[0]["conteudo"]] == ["§ 2º", "I"]  # inciso + parágrafo-pai

    r = f.filtrar_artigos(arts, ["2025"])
    assert r[0]["artigo"]["nome"] == "Art. 2º-A" and len(r[0]["conteudo"]) == 1  # artigo novo inteiro

    r = f.filtrar_artigos(arts, ["2019", "2026"], leis_alteradoras=["15.358"])
    assert len(r) == 1 and [c["nome"] for c in r[0]["conteudo"]] == ["§ 2º", "I"]


def test_relatorio(texto):
    linhas = f.relatorio_alteracoes([("Código Penal", texto)], ["2026"])
    assert linhas == [{"diploma": "Código Penal", "dispositivo": "Art. 121, § 2º, I",
                       "acao": "Redação dada", "lei_alteradora": "Lei 15.358", "ano": "2026"}]


def test_ano_em_numero_nao_e_falso_positivo():
    arts = f.parse_texto_legal("Art. 5º Multa de R$ 2.026,00 conforme Lei nº 12.026.")
    assert f.filtrar_artigos(arts, ["2026"]) == []


def test_escape_e_unicode():
    s = f.escapar_latex("50% & $ → ✓ “ok” § 1º")
    assert r"\%" in s and r"\&" in s and "→" not in s and "✓" not in s


@pytest.mark.skipif(shutil.which("pdflatex") is None, reason="pdflatex não instalado")
@pytest.mark.parametrize("anos", [["VADE COMPLETO"], ["2026"]])
def test_compila_pdf(texto, anos):
    status, res = f.compilar_pdf([("Código Penal & cia_1", texto)], anos_destaque=anos)
    assert status == "sucesso", res
    assert res[:4] == b"%PDF"


# ---------------------------------------------------------------- v2: hierarquia/sumário
CP = """<html><body>
<p>DECRETO-LEI N\xba 2.848, DE 7 DE DEZEMBRO DE 1940</p>
<p>C\xf3digo Penal.</p>
<p>PARTE GERAL</p>
<p>T\xcdTULO I</p><p>DA APLICA\xc7\xc3O DA LEI PENAL</p>
<p>Anterioridade da Lei</p>
<p>Art. 1\xba - N\xe3o h\xe1 crime sem lei anterior que o defina. (Reda\xe7\xe3o dada pela Lei n\xba 7.209, de 11.7.1984)</p>
<p>Lei penal no tempo</p>
<p>Art. 2\xba - Ningu\xe9m pode ser punido por fato que lei posterior deixa de considerar crime.</p>
<p>Art. 10 - O dia do come\xe7o inclui-se no c\xf4mputo do prazo.</p>
<p>T\xcdTULO II</p><p>DO CRIME</p>
<p>Art. 13 - O resultado (...) \xe9 imput\xe1vel a quem lhe deu causa.</p>
<p>Crime consumado</p>
<p>I - consumado, quando nele se re\xfanem todos os elementos;</p>
<p>PARTE ESPECIAL</p>
<p>T\xcdTULO I</p><p>DOS CRIMES CONTRA A PESSOA</p>
<p>CAP\xcdTULO I</p><p>DOS CRIMES CONTRA A VIDA</p>
<p>Homic\xeddio simples</p>
<p>Art. 121. Matar algu\xe9m:</p>
<p>\xa7 2\xba Se o homic\xeddio \xe9 cometido:</p>
<p>I - mediante paga \xe0 v\xedtima; (Reda\xe7\xe3o dada pela Lei n\xba 15.358, de 2026)</p>
</body></html>""".encode("cp1252")


def test_codificacao_cp1252_sem_meta():
    t = f.html_para_texto(CP)
    assert "Não há crime" in t and "Lei nº 7.209" in t and "paga à vítima" in t


def test_artigo_com_travessao_nao_vira_sufixo():
    a = f.parse_texto_legal("Art. 10 - O dia do começo inclui-se no cômputo do prazo.")[0]
    assert a["artigo"] == {"nome": "Art. 10", "resto": "O dia do começo inclui-se no cômputo do prazo."}
    a = f.parse_texto_legal("Art. 121-A. Novo crime.")[0]
    assert a["artigo"]["nome"] == "Art. 121-A"


def test_estrutura_e_epigrafes():
    arts = {a["artigo"]["nome"]: a for a in f.parse_texto_legal(f.html_para_texto(CP))}
    assert arts["Art. 1º"]["epigrafe"] == "Anterioridade da Lei"
    assert arts["Art. 2º"]["epigrafe"] == "Lei penal no tempo"
    assert arts["Art. 1º"]["conteudo"] == []  # a epígrafe do art. 2º não vaza para o art. 1º
    assert [r for _, r, _ in arts["Art. 13"]["trilha"]] == ["PARTE GERAL", "TÍTULO II"]
    assert arts["Art. 13"]["conteudo"][0] == {"tipo": "RUBRICA", "nome": "", "resto": "Crime consumado"}
    assert arts["Art. 121"]["trilha"] == ((0, "PARTE ESPECIAL", ""), (2, "TÍTULO I", "DOS CRIMES CONTRA A PESSOA"),
                                          (3, "CAPÍTULO I", "DOS CRIMES CONTRA A VIDA"))
    assert arts["Art. 121"]["epigrafe"] == "Homicídio simples"


def test_ordem_hierarquica():
    nomes = ["Lei de Execução Penal (Lei nº 7.210/1984)", "Código Penal (Decreto-Lei nº 2.848/40)",
             "Lei de Organizações Criminosas (Lei nº 12.850/2013)", "Código Civil (Lei nº 10.406/2002)",
             "Constituição Federal (1988)", "Código Tributário Nacional (Lei nº 5.172/1966)",
             "Legislação adicional 1"]
    textos = {"Legislação adicional 1": "LEI COMPLEMENTAR Nº 64, DE 18 DE MAIO DE 1990\nArt. 1º ..."}
    ordem = [n for n, _ in f.ordenar_por_hierarquia([(n, textos.get(n, "")) for n in nomes])]
    assert ordem == ["Constituição Federal (1988)", "Código Tributário Nacional (Lei nº 5.172/1966)",
                     "Legislação adicional 1", "Código Civil (Lei nº 10.406/2002)",
                     "Código Penal (Decreto-Lei nº 2.848/40)", "Lei de Execução Penal (Lei nº 7.210/1984)",
                     "Lei de Organizações Criminosas (Lei nº 12.850/2013)"]
    assert f.identificar_norma("x\nLEI Nº 15.358, DE 20 DE NOVEMBRO DE 2026\n") == "Lei nº 15.358, de 20 de novembro de 2026"


@pytest.mark.skipif(shutil.which("pdftotext") is None or shutil.which("pdflatex") is None,
                    reason="pdflatex/pdftotext ausentes")
def test_pdf_com_sumario_e_hierarquia(tmp_path):
    import subprocess
    status, pdf = f.compilar_pdf([("Código Penal", f.html_para_texto(CP))], anos_destaque=["2026"])
    assert status == "sucesso", pdf
    (tmp_path / "a.pdf").write_bytes(pdf)
    txt = subprocess.run(["pdftotext", str(tmp_path / "a.pdf"), "-"], capture_output=True, text=True).stdout
    assert "Sumário" in txt and "TÍTULO I – DOS CRIMES CONTRA A PESSOA" in txt
    assert "CAPÍTULO I" in txt and "Homicídio simples" in txt
    assert "PARTE GERAL" not in txt  # no filtro 2026 só aparece a divisão do art. 121


# ---------------------------------------------------------------- v3: aspas e pontilhados
@pytest.mark.skipif(shutil.which("pdflatex") is None, reason="pdflatex não instalado")
def test_aspas_e_pontilhado_compilam():
    txt = ('Art. 1.426. Texto.\nDo conhecimento de depósito ou "warrant"\nArt. 1.427. Outro "x".\n'
           'Art. 2º ' + "." * 90 + ' (NR)')
    for sumario in (True, False):
        status, res = f.compilar_pdf([("CC", txt)], anos_destaque=["VADE COMPLETO"], sumario=sumario)
        assert status == "sucesso", res[-800:]


def test_acao_normalizada():
    acoes = [a["acao"] for a in f.extrair_alteracoes(
        "(Incluída pela Lei nº 1.000, de 2020) (Redação dada pela Lei nº 2.000, de 2021) "
        "(Revogada pela Lei nº 3.000, de 2022)")]
    assert acoes == ["Incluído", "Redação dada", "Revogado"]
