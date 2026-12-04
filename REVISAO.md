# Revisão — vademecum_scrapper_legal_tech

Data da revisão: 03/12/2026 · Commit analisado: `main` (clone raso)

Arquivos desta pasta:

| Arquivo | O que é |
|---|---|
| `formatador.py` | Versão corrigida (substitui o original) |
| `app.py` | Versão corrigida (substitui o original) |
| `requirements.txt` / `packages.txt` | Dependências Python e pacotes do sistema (Streamlit Cloud) |
| `test_formatador.py` | 8 testes automatizados (`python -m pytest -q`) |
| `REVISAO.md` | Este relatório |

---

## 1. Bugs críticos (impedem o objetivo do projeto)

| # | Onde | Problema | Efeito | Correção |
|---|---|---|---|---|
| 1 | `formatador.py:394` | `\usepackage[utf8]{utf8}`: o pacote `utf8.sty` não existe | **Nenhum PDF é gerado.** Testado com pdflatex: `File 'utf8.sty' not found … Fatal error` | Linha removida |
| 2 | `formatador.py:286` | O texto do inciso é lido de `group(4)` (último pedaço do numeral romano), em vez de `group(5)` | `"I - mediante paga… (Incluído pela Lei nº 15.358, de 2026)"` vira só `"I"`. **A alteração some e o filtro por ano não acha nada.** | Regex reescrita com grupos nomeados corretamente |
| 3 | `formatador.py:245` | `get_text(separator='\n')` quebra linha em **cada** tag inline (`<a>`, `<span>`, `<font>`) | As notas `(Redação dada pela Lei nº X, de 2026)` ficam em 3 linhas soltas e o caput/inciso não é reconhecido como alterado | Quebra de linha só em `<p>`, `<br>`, `<div>`… Quebras do código-fonte do HTML viram espaço |
| 4 | `formatador.py:242` | Só remove `<strike>/<s>/<del>`; o Planalto também risca com `style="text-decoration: line-through"` | Texto revogado aparece no "vade atualizado" | Remove também esses elementos |
| 5 | `formatador.py:258` | `Art\.\s*\d+` não aceita milhar | `Art. 1.001` vira `Art. 1` (CC, CPC e CLT têm mais de 1.000 artigos) | `\d{1,3}(?:\.\d{3})*` |
| 6 | `formatador.py:259` | `°` (grau) ≠ `º` (ordinal, usado pelo Planalto) | `§ 1º` vira nome `§ 1` e texto `º Se o agente…` | Aceita `º`, `°` e `o` |

## 2. Bugs médios

- **Filtro de ano por substring** (`ano in texto`): qualquer "2025" no texto contava como alteração (ex.: `(Vide ADI 2025)`). Agora as notas são interpretadas (ação, norma, número e ano), e as remissões "Vide/Vigência" são ignoradas.
- **Regex de inciso com `IGNORECASE`**: palavras iniciadas por letras romanas minúsculas podiam virar incisos.
- **babel `pt-BR`** sem `texlive-lang-portuguese` no `packages.txt`: troquei para `brazilian` e adicionei o pacote.
- **Caracteres fora do Latin-1** (→, ✓, emojis, espaço de largura zero) geravam erros no LaTeX. Agora passam por um sanitizador.
- **`\\` no fim de cada linha** gerava avisos "underfull" ou erros "There's no line here to end". Substituído por `\par` e macros `\inc`/`\ali` com recuo pendente.
- **CLT rotulada como DL 5.430/1943**: o correto é **5.452/1943**. CTN: Lei 5.172 é de **1966**.
- **`scraper_constituicao`** é importado mas não existe no repositório (cai sempre no fallback).
- **Logs** eram gravados em `session_state` e nunca exibidos. Agora aparecem em "Console de auditoria".
- **README.md** está em UTF-16 (aparece com espaços entre as letras no GitHub). Salve como UTF-8.
- **Segurança (SSRF)**: o campo "URLs adicionais" aceitava qualquer endereço. Num app público, isso permite usar seu servidor para acessar endereços internos. Agora só `planalto.gov.br` é aceito.

## 3. Gargalos de desempenho (medidos)

| Gargalo | Antes | Depois |
|---|---|---|
| Caixas `tcolorbox` em ~2.000 artigos (filtro por ano) | 12,4 s de pdflatex | **1,5 s** com `\fcolorbox` (mesmo visual) |
| Toda interação com qualquer widget refaz o base64 do PDF e o loop JS byte a byte | O(tamanho do PDF) a cada clique | base64 calculado 1 vez; preview só se < 8 MB |
| Sem cache: cada clique em "Iniciar" baixa tudo de novo + `sleep(1)` por lei | N × (download + 1 s) | `st.cache_data` por 12 h |
| `resp.apparent_encoding` (chardet sobre páginas de 2–4 MB) | segundos por página | BeautifulSoup lê o `<meta charset>` direto dos bytes |
| `requests.get` sem sessão/retry; timeout de 15 s (o Planalto costuma ser lento) | falhas intermitentes | `Session` + retry exponencial (429/5xx), timeout (10 s, 60 s) |
| `latex += …` em loop (cópia quadrática) | O(n²) | lista + `"".join` |
| `tempfile.mkdtemp()` nunca removido | disco do servidor enche | `TemporaryDirectory()` + PDF em bytes |
| Timeout do pdflatex de 60 s | "VADE COMPLETO" com vários códigos estourava | 300 s, com `-halt-on-error` e mensagem clara |
| `pandas`/`openpyxl` instalados sem uso | — | `pandas` agora é usado na tabela de alterações; `openpyxl` removido |

## 4. Novo recurso: "o que mudou no ano"

`formatador.relatorio_alteracoes()` gera uma linha por dispositivo alterado:

| diploma | dispositivo | acao | lei_alteradora | ano |
|---|---|---|---|---|
| Código Penal | Art. 121, § 2º, I | Redação dada | Lei 15.358 | 2026 |

No app há o campo **"Somente alterações feitas pela(s) lei(s)"**: digitando `15.358`, o PDF e a tabela mostram só o que essa lei mudou no CP, na LEP, na Lei 12.850/2013 etc. A tabela também pode ser baixada em CSV.
Também adicionei ao menu a **Lei 12.850/2013 (Organizações Criminosas)** e a **Lei 11.343/2006 (Drogas)**.

## 5. Pendências que não consegui verificar daqui

- **O acesso ao planalto.gov.br estava bloqueado nesta sessão.** Os testes usam HTML no formato do Planalto, não as páginas reais. Rode uma vez com o Código Penal e a LEP e confira.
- **URLs "compilado"** (CPP, CC, CTN, CLT, CDC, ECA, Código Eleitoral, Estatuto da Pessoa Idosa): cada uma tem a URL original como fallback automático, mas vale abrir no navegador.
- **Lei 12.850 / LEP**: se a página do Planalto não trouxer as notas `(Incluído pela Lei nº 15.358, de 2026)`, o filtro não tem como detectar a alteração. Nesse caso, use o modo "VADE COMPLETO" ou cole o texto.

## 6. Como aplicar no seu projeto (Windows / VS Code)

```powershell
# 1. Copie formatador.py, app.py, requirements.txt, packages.txt e test_formatador.py
#    para C:\Users\cacma\OneDrive\Documentos\GitHub\vademecum_scrapper_legal_tech
# 2. Instale e teste:
pip install -r requirements.txt
python -m pytest -q test_formatador.py
streamlit run app.py
```

Para gerar o PDF no Windows, é preciso ter o **MiKTeX** (ou o TeX Live) com `pdflatex` no PATH. O MiKTeX baixa sozinho `lmodern`, `babel-portuges` e `fancyhdr` na primeira compilação.

---

## 7. Versão 2: sumário, hierarquia e correções vistas no PDF gerado

**Bugs encontrados no PDF de 861 páginas que você gerou (eram da minha versão 1):**

| Sintoma no PDF | Causa | Correção |
|---|---|---|
| "Nao", "execuçao", "Lei **ns** 7.209", "**r** reparação" | A detecção automática leu a página como *windows-1250*: ã→ă, º→ş, à→ŕ. Depois o sanitizador tirou os acentos. | `decodificar_html()`: UTF-8 estrito ou windows-1252, sem detecção automática |
| "**Art. 10 - O** dia..." (o "O" em negrito) | A regex aceitava " - O" como sufixo (como em 10-A) | Sufixo só sem espaços: `121-A`, `2º-B` |
| "Lei penal no tempo" no fim do art. 1º | Epígrafes (rubricas) eram presas ao artigo anterior | Agora viram a epígrafe do artigo seguinte, em itálico |
| "TÍTULO II / DO CRIME" como texto solto | Divisões não eram reconhecidas | Viram cabeçalhos centralizados e entram no sumário |

**Novos recursos:**
- **Capa + sumário clicável** com número de página: diplomas e os 2 primeiros níveis de divisão (CP: Parte e Título; CF: Título e Capítulo). Todos os níveis aparecem nos **marcadores do PDF** (painel lateral do leitor).
- **Ordem hierárquica dos diplomas**: Constituição → Emendas → Leis Complementares (inclui o CTN, recepcionado como LC) → Códigos (CC, CPC, CP, CPP, CLT, CDC, CE) → Leis ordinárias e Decretos-Leis (por ano) → Decretos. Pode ser desligada no app.
- **Hierarquia também no modo "alterações"**: a alteração do art. 121 aparece sob PARTE ESPECIAL › TÍTULO I › CAPÍTULO I. Só as divisões que contêm artigos alterados são impressas.
- Cada diploma começa em **página nova**, e o **cabeçalho mostra o diploma atual**.
- URLs adicionais recebem o nome lido da própria página (ex.: "Lei nº 15.358, de ...").
- O pdflatex roda 2× quando há sumário (a 1ª passada calcula as páginas). Teste com 119 páginas e 4 diplomas: ~3 s.

## 8. Versão 3: erro fatal com aspas ("warrant")

- **Erro:** `! Argument of \language@active@arg" has an extra }` em `...depósito ou "warrant"}`. A babel em português trata `"` como atalho; uma aspa colada no `}` quebra a compilação. **Correção:** `babel` com `shorthands=off`, e `"` escapado como `\textquotedbl{}`.
- **"Overfull \hbox"** (avisos, não erros): linhas que passavam alguns pontos da coluna. Adicionado `\emergencystretch=3em`. Sequências `.......` (texto omitido nas leis alteradoras, "(NR)") viram pontilhado elástico.
- **Tabela:** "Incluída"/"Revogada" agrupadas como "Incluído"/"Revogado".
- **Teste geral:** todos os caracteres imprimíveis do Latin-1 + pontuação tipográfica, em epígrafe, caput, §, inciso, alínea, título e nome do diploma, compilam nos 4 modos.
- O seu CSV (8.599 alterações em 21 diplomas, acentos corretos) mostra a Lei 15.358 em 55 dispositivos: CP 21, LEP 17, CPP 12, Lei de Drogas 2, Código Eleitoral 2, Crimes Hediondos 1.
