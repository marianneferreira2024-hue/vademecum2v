"""
app.py (versão revisada) — Streamlit

Mudanças principais em relação ao original:
  * Cache da raspagem (st.cache_data, 12 h): mudar um filtro não baixa tudo de novo.
  * PDF guardado em memória (bytes) no session_state; base64 do preview calculado UMA vez
    e só para PDFs pequenos (antes era refeito a cada interação com qualquer widget).
  * URLs adicionais restritas ao planalto.gov.br (evita SSRF se o app for público).
  * Novo painel "Alterações legislativas" (tabela + CSV) e filtro por lei alteradora,
    ex.: 15.358 -> mostra só os dispositivos mexidos por essa lei.
  * Console de auditoria agora é exibido (antes os logs eram gravados e nunca mostrados).
  * Rótulo da CLT corrigido (DL 5.452/1943) e URLs "compiladas" com fallback.
"""
import base64
import re
import time
from datetime import datetime

import pandas as pd
import streamlit as st

import formatador

st.set_page_config(page_title="VADE ATUALIZADO LegalTech", page_icon="⚖", layout="wide")

P = "https://www.planalto.gov.br/ccivil_03/"
# Cada entrada aceita uma lista de URLs: a primeira que responder 200 é usada.
# As versões "compilado" trazem o texto atualizado; a original fica como fallback.
# >>> Confira cada link no navegador: esta revisão não conseguiu acessar o Planalto. <<<
MAPA_LEIS = {
    "Constituição Federal (1988)": [P + "constituicao/constituicao.htm"],
    "Código Penal (Decreto-Lei nº 2.848/40)": [P + "decreto-lei/del2848compilado.htm"],
    "Código de Processo Penal (Decreto-Lei nº 3.689/41)": [P + "decreto-lei/del3689compilado.htm", P + "decreto-lei/del3689.htm"],
    "Lei de Crimes Hediondos (Lei nº 8.072/90)": [P + "leis/l8072.htm"],
    "Lei de Organizações Criminosas (Lei nº 12.850/2013)": [P + "_ato2011-2014/2013/lei/l12850.htm"],
    "Lei de Drogas (Lei nº 11.343/2006)": [P + "_ato2004-2006/2006/lei/l11343.htm"],
    "Lei de Execução Penal (Lei nº 7.210/1984)": [P + "leis/l7210.htm"],
    "Lei de Contravenções Penais (Decreto-Lei nº 3.688/41)": [P + "decreto-lei/del3688.htm"],
    "Lei Maria da Penha (Lei nº 11.340/2006)": [P + "_ato2004-2006/2006/lei/l11340.htm"],
    "Lei de Introdução às Normas do Direito Brasileiro (LINDB)": [P + "decreto-lei/del4657compilado.htm"],
    "Código Civil (Lei nº 10.406/2002)": [P + "leis/2002/l10406compilada.htm", P + "leis/2002/l10406.htm"],
    "Código de Processo Civil (Lei nº 13.105/2015)": [P + "_ato2015-2018/2015/lei/l13105.htm"],
    "Código Tributário Nacional (Lei nº 5.172/1966)": [P + "leis/l5172compilado.htm", P + "leis/l5172.htm"],
    "Consolidação das Leis do Trabalho (Decreto-Lei nº 5.452/1943)": [P + "decreto-lei/del5452compilado.htm", P + "decreto-lei/del5452.htm"],
    "Código de Defesa do Consumidor (Lei nº 8.078/1990)": [P + "leis/l8078compilado.htm", P + "leis/l8078.htm"],
    "Código Eleitoral (Lei nº 4.737/1965)": [P + "leis/l4737compilado.htm", P + "leis/l4737.htm"],
    "Estatuto da Criança e do Adolescente (Lei nº 8.069/1990)": [P + "leis/l8069compilado.htm", P + "leis/l8069.htm"],
    "Estatuto da Pessoa Idosa (Lei nº 10.741/2003)": [P + "leis/2003/l10.741compilado.htm", P + "leis/2003/l10.741.htm"],
    "Estatuto da Igualdade Racial (Lei nº 12.288/2010)": [P + "_ato2007-2010/2010/lei/l12288.htm"],
    "Estatuto da Pessoa com Deficiência (Lei nº 13.146/2015)": [P + "_ato2015-2018/2015/lei/l13146.htm"],
    "Regime Jurídico dos Servidores Públicos (Lei nº 8.112/1990)": [P + "leis/l8112cons.htm"],
    "Lei de Licitações e Contratos (Lei nº 14.133/2021)": [P + "_ato2019-2022/2021/lei/l14133.htm"],
}

LIMITE_PREVIEW_MB = 8


@st.cache_data(ttl=12 * 3600, show_spinner=False)
def raspar_cache(urls: tuple) -> str:
    """Raspagem com cache de 12 h (a chave é a tupla de URLs)."""
    return formatador.raspar_portal_planalto(list(urls))


# ----------------------------------------------------------------- estado/log
st.session_state.setdefault("logs", [])


def registrar_log(texto, tipo="Info"):
    st.session_state["logs"].insert(0, {"hora": datetime.now().strftime("%H:%M:%S"), "tipo": tipo, "texto": texto})
    del st.session_state["logs"][200:]


# ----------------------------------------------------------------- cabeçalho
st.markdown("<h1 style='text-align:center;'>⚖️ Inteligência Documental em Lote - VADE ATUALIZADO</h1>", unsafe_allow_html=True)
st.markdown("<p style='text-align:center;color:#64748B;'>Desenvolvido por: Marianne Ramos Ferreira</p>", unsafe_allow_html=True)
st.divider()

col_esq, col_dir = st.columns(2)

with col_esq:
    st.subheader("📥 Configuração da Coleta")
    fonte = st.radio("Como deseja inserir a legislação?",
                     ["Capturar do Portal Planalto", "Colar texto bruto"])

    lista_fontes = []  # (nome, [urls]) ou (nome, texto)
    if fonte == "Capturar do Portal Planalto":
        selecionadas = st.multiselect("Diplomas:", list(MAPA_LEIS), default=["Código Penal (Decreto-Lei nº 2.848/40)"])
        extras = st.text_area("URLs adicionais do Planalto (uma por linha):", placeholder="https://www.planalto.gov.br/...")
        lista_fontes = [(n, MAPA_LEIS[n]) for n in selecionadas]
        for i, linha in enumerate(u.strip() for u in extras.splitlines()):
            m = re.search(r"https?://[^\s\]\)'\"]+", linha)
            if not m:
                continue
            if formatador.url_permitida(m.group(0)):
                lista_fontes.append((f"Legislação adicional {i + 1}", [m.group(0)]))
            else:
                st.warning(f"Ignorada (só planalto.gov.br é aceito): {m.group(0)}")
    else:
        texto = st.text_area("Cole os artigos aqui:", height=200)
        if texto.strip():
            lista_fontes = [("Texto colado", texto)]

    st.markdown("---")
    st.subheader("⚙️ O que você quer gerar?")
    ano_atual = datetime.now().year
    modo = st.radio(
        "Modo:",
        ["📘 Atualizar meu vade (alterações desde a edição)",
         "📅 Alterações de anos específicos",
         "📚 VADE COMPLETO (texto integral)"],
    )

    if modo.startswith("📘"):
        c1, c2 = st.columns([1, 1])
        with c1:
            edicao = st.selectbox("Ano da edição do seu vade:",
                                  list(range(ano_atual, 1999, -1)), index=1)
        with c2:
            incluir_ano_edicao = st.checkbox(
                f"Incluir alterações do próprio ano de {edicao}", value=True,
                help="Marque se o seu vade foi impresso no início do ano e pode não ter as "
                     "mudanças feitas ao longo dele.")
        inicio = edicao if incluir_ano_edicao else edicao + 1
        anos_finais = [str(a) for a in range(inicio, ano_atual + 1)]
        st.info(f"Serão coletadas as alterações de **{', '.join(anos_finais) or '—'}**.")
    elif modo.startswith("📅"):
        c1, c2 = st.columns([2, 1])
        with c1:
            anos_sel = st.multiselect("Anos:", [str(a) for a in range(ano_atual, 1999, -1)],
                                      default=[str(ano_atual)])
        with c2:
            anos_txt = st.text_input("Outros anos:", placeholder="Ex: 1998")
        anos_finais = sorted(set(anos_sel) | set(re.findall(r"\b(?:19|20)\d{2}\b", anos_txt)))
    else:
        anos_finais = ["VADE COMPLETO"]
        st.info("Todos os artigos vigentes serão incluídos na íntegra (texto revogado é removido).")

    leis_txt = st.text_input("Somente alterações feitas pela(s) lei(s) (opcional):",
                             placeholder="Ex: 15.358, 13.964")
    leis_filtro = [x.strip() for x in leis_txt.split(",") if x.strip()]

    st.markdown("---")
    st.subheader("📑 Organização do PDF")
    o1, o2 = st.columns(2)
    with o1:
        com_sumario = st.checkbox("Incluir capa e sumário clicável", value=True,
                                  help="Lista diplomas, Partes, Livros, Títulos e Capítulos com página. "
                                       "Os níveis mais profundos ficam nos marcadores do PDF.")
    with o2:
        ordenar = st.checkbox("Ordenar pela hierarquia das normas", value=True,
                              help="Constituição > Emendas > Leis Complementares (inclui CTN) > "
                                   "Códigos > Leis ordinárias/Decretos-Leis > Decretos. "
                                   "Desmarcado: mantém a ordem em que você selecionou.")
    titulo_pdf = st.text_input("Título da capa:", value="Vade Mecum Atualizado")

    if st.button("🚀 Iniciar coleta e compilação", width="stretch"):
        if not anos_finais:
            st.warning("Selecione ao menos um ano ou VADE COMPLETO.")
        elif not lista_fontes:
            st.warning("Nenhuma fonte selecionada.")
        else:
            fila = []
            if fonte == "Capturar do Portal Planalto":
                barra, status = st.progress(0.0), st.empty()
                for i, (nome, urls) in enumerate(lista_fontes):
                    status.markdown(f"**Coletando ({i + 1}/{len(lista_fontes)}):** {nome}")
                    t0 = time.perf_counter()
                    txt = raspar_cache(tuple(urls))
                    dt = time.perf_counter() - t0
                    if txt.startswith("Erro"):
                        st.error(f"Falha em {nome}: {txt}")
                        registrar_log(f"{nome}: {txt}", "Erro")
                    else:
                        if nome.startswith("Legislação adicional"):
                            nome = formatador.identificar_norma(txt) or nome  # ex.: "Lei nº 15.358, de ..."
                        fila.append((nome, txt))
                        registrar_log(f"{nome}: {len(txt):,} caracteres em {dt:.1f}s", "Sucesso")
                    barra.progress((i + 1) / len(lista_fontes))
                status.empty()
                barra.empty()
            else:
                fila = lista_fontes

            if fila and ordenar:
                fila = formatador.ordenar_por_hierarquia(fila)
                registrar_log("Ordem: " + " → ".join(n for n, _ in fila), "Info")
            if fila:
                st.session_state["alteracoes"] = formatador.relatorio_alteracoes(fila, anos_finais, leis_filtro)
                with st.spinner("Gerando PDF (LaTeX)..."):
                    t0 = time.perf_counter()
                    ok, res = formatador.compilar_pdf(
                        fila, anos_destaque=anos_finais, leis_alteradoras=leis_filtro,
                        sumario=com_sumario, ordenar=False, titulo=titulo_pdf or "Vade Mecum")
                if ok == "sucesso":
                    st.session_state["pdf_bytes"] = res
                    st.session_state["pdf_b64"] = (base64.b64encode(res).decode()
                                                   if len(res) < LIMITE_PREVIEW_MB * 2**20 else None)
                    registrar_log(f"PDF gerado ({len(res) / 2**20:.1f} MB) em {time.perf_counter() - t0:.1f}s", "Sucesso")
                    st.success("Compilação concluída!")
                else:
                    registrar_log("Falha na compilação LaTeX", "Erro")
                    st.error("Falha na compilação do PDF.")
                    st.text_area("Log técnico:", value=res, height=200)
            else:
                st.error("Nenhum texto válido foi coletado.")

with col_dir:
    st.subheader("📄 Resultados")
    alteracoes = st.session_state.get("alteracoes")
    if alteracoes is not None:
        st.markdown(f"**Alterações legislativas encontradas:** {len(alteracoes)}")
        if alteracoes:
            df = pd.DataFrame(alteracoes)
            resumo = df.groupby(["lei_alteradora", "ano"]).size().reset_index(name="dispositivos")
            st.dataframe(resumo.sort_values(["ano", "lei_alteradora"], ascending=False),
                         width="stretch", hide_index=True)
            with st.expander("Ver dispositivo a dispositivo"):
                st.dataframe(df, width="stretch", hide_index=True)
            st.download_button("⬇️ Baixar tabela (CSV)", df.to_csv(index=False).encode("utf-8-sig"),
                               "alteracoes.csv", "text/csv")

    pdf = st.session_state.get("pdf_bytes")
    if pdf:
        st.download_button("📥 Baixar Vade Mecum (PDF)", pdf, "VadeMecum_Compilado.pdf",
                           "application/pdf", width="stretch")
        b64 = st.session_state.get("pdf_b64")
        if b64:
            html_preview = f"""
<iframe id="v" width="100%" height="580" style="border:1px solid #64748B;border-radius:8px"></iframe>
<script>
fetch("data:application/pdf;base64,{b64}").then(r => r.blob())
  .then(b => document.getElementById('v').src = URL.createObjectURL(b));
</script>"""
            if hasattr(st, "iframe"):  # Streamlit >= 1.52
                st.iframe(html_preview, height=600)
            else:
                st.components.v1.html(html_preview, height=600)
        else:
            st.info(f"PDF maior que {LIMITE_PREVIEW_MB} MB: use o botão de download.")

    with st.expander("🧾 Console de auditoria"):
        st.dataframe(pd.DataFrame(st.session_state["logs"]), width="stretch", hide_index=True)
