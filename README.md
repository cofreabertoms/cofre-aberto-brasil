# Cofre Aberto Brasil

**Transparência pública do Brasil, a partir de fontes oficiais.**

O Cofre Aberto Brasil organiza e confere dados públicos de gasto e de mandato
em âmbito nacional, com a mesma identidade e as mesmas regras de conferência
do Cofre Aberto MS. Mato Grosso do Sul é o estado-modelo; a cobertura nacional
começa pela camada parlamentar federal e avança estado a estado, com a
cobertura de cada recorte sempre declarada.

## Estado atual

V1.1 (15/12/2026): capa de abertura igual à Home do Cofre Aberto MS (foto do
cofre em `assets/capa/`, mesma imagem do projeto, texto nacional) e duas
bases novas. **Municípios**: lista oficial IBGE dos 5.570 municípios com
população estimada 2026, página por município (`site/municipio/<uf>-<slug>/`),
eleitos de 2024 do TSE (prefeito em 5.556; 14 sem prefeito no arquivo como
"não verificado" com motivo; 58.165 vereadores; nome reservado do projeto
omitido também em eleito homônimo) e camada SICONFI (RREO/RGF: receita,
despesa, pessoal e limite, saúde, educação/FUNDEB, dívida) coletada para
40 municípios na primeira amostra (RR inteira + capitais, 40 com entrega,
80 percentuais recomputados sem divergência) — o rodízio diário no Actions
completa os 5.570 em 3 rodadas, gravando UF a UF; sem entrega coletada é
"não verificado" com o bimestre faltante, nunca zero. **Alertas PNCP**:
coleta nacional em rodízio por UF com limitador anti-429; primeira cobertura
AC, AL, AP e RR (8.081 compras analisadas) e 58 alertas de regra objetiva
publicados (34 dispensa acima do teto, 12 possível fracionamento, 2
sancionada contratada, 10 inexigibilidade em série), cobertura por UF
declarada na página — UF não coletada é "não verificado", não zero
contratação. ICP ganhou as bases Municípios (peso 3, nota 50) e PNCP/alertas
(peso 2, nota 50), nível 1 com teto honesto de cobertura parcial, sem nota
geral. Site gerado: 6.202 páginas.

**V1 no ar desde 15/12/2026 em
https://cofreabertoms.github.io/cofre-aberto-brasil/** (GitHub Pages,
Source: GitHub Actions, sem domínio personalizado). O site é gerado pelo
workflow `publicar.yml` a partir de `dados/` + `scripts/`; a pasta `site/`
não é versionada. O domínio planejado, `cofreabertobrasil.com.br`, ainda
não foi registrado pelo responsável pelo projeto — quando registrar e
apontar o DNS, entra o arquivo CNAME e o endereço próprio assume.

Coleta diária ativa (`coleta.yml`, horários America/Campo_Grande): Senado
00:37, Presidência 01:47, STF 02:17, Emendas 03:07, municípios/SICONFI em
rodízio de 3 rodadas (04:37, 05:37 e 06:37), CEAP/Câmara 13:07 e PNCP em
rodízio por UF às 15:07.
Cada coleta commita só a sua base e dispara a republicação do site; se a
verificação (contagens, CPF = 0, nome proibido = 0, HTML, links) falhar,
nada é publicado.

Coleta nacional da CEAP (15/12/2026, primeira rodada no GitHub Actions):
136.025 notas de 2026 no arquivo anual oficial da Câmara, R$ 175.846.035,17,
565 deputados com nota (511 dos 513 em exercício; 54 suplentes/fora da
lista em exercício também com nota, registrados na conferência) e 2 em
exercício sem nota na fonte (Amom Mandel/AM e Moaceny Félix/CE), como
"não verificado" com motivo. Conferência interna soma das notas × soma das
categorias × total gravado sem divergência; o CSV anual não traz total
declarado por deputado, e isso está declarado em
`dados/ceap/2026/conferencia.json`. Ranking da Câmara liberado com a média
dos 511 (R$ 331.830,26) ao lado. Fornecedor homônimo do nome reservado do
projeto tem o nome omitido na publicação e nos dados (valor e CNPJ ficam).

Bloco 1+2 (15/12/2026): estrutura do repositório, base nacional do Senado
migrada e conferida (80 senadores, 17.473 notas de 2026) e fichas geradas
para 513 deputados federais e 80 senadores. A coleta nacional da CEAP da
Câmara (`scripts/coletar_ceap.py`) foi semeada com os 8 de MS e rodou
nacional no GitHub Actions em 15/12/2026 (números no estado atual, acima).

Bloco 3 (15/12/2026): capa com números reais coletados, mapa em blocos dos 27
estados colorido pela cota média dos senadores da UF, grade das UFs com MS em
destaque, painel leve por UF (`site/uf/<uf>/`), busca nacional sem servidor
(índice próprio gerado em `site/busca-indice.js`; troca por Pagefind prevista
no workflow de publicação), ranking do Senado com a média ao lado (o de
deputados entra pelo mesmo gerador quando a CEAP nacional coletar; até lá,
"não verificado" com motivo, sem ranking parcial), navegação entre capa, UFs,
fichas e índices, e `sitemap.xml`. Gerador: `scripts/gerar_site.py`;
verificação: `scripts/verificar_site.py` (contagens, CPF, HTML, links).

Bloco 4 (15/12/2026): emendas parlamentares nacionais coletadas do download
em massa oficial da CGU/Portal da Transparência (6.164 emendas de 2026, 592
autores individuais e 38 coletivos separados; empenhado, liquidado e pago
separados, nunca somados; indicado como "não verificado" porque o arquivo em
massa não publica a dotação por emenda; recomputação linha a linha com
diferença de R$ 0,00 e confronto dos 11 autores de MS com a coleta anterior
pela API, 11/11 sem divergência), Presidência e STF migrados da base já
coletada do Cofre Aberto MS com origem e data da coleta original declaradas
(nome de viajante servidor não é publicado; ministros são nomeados), ICP por
base em `site/icp/` (sem nota geral ainda; Senado 40 com a divergência aberta
de R$ 153.110,90 visível, Câmara/CEAP 70 com teto de cobertura à época (68 após a coleta nacional), emendas 47,
Presidência 50, STF 50 — fórmula do ICP do MS sem afrouxar) e workflows do
GitHub Actions prontos em `.github/workflows/` (coleta diária por base e
publicação no GitHub Pages), rodando a partir deste repositório.

CSVs das bases publicadas (15/12/2026): `scripts/gerar_csvs.py` gera em
`site/dados/` os arquivos abertos (CC BY 4.0) de senadores (cota, categorias
e notas), deputados (base nacional + CEAP dos 8 de MS, cobertura declarada),
emendas de 2026 por autor com etapas separadas, Presidência e STF resumidos
e ICP por base, com página índice em `site/dados/index.html` ligada na capa e
na página do ICP. Sem CPF, divergência em coluna própria, ausência como
"não verificado" com motivo.

Escopo previsto da V1 (lançamento nacional parlamentar):

- Capa com mapa em blocos dos 27 estados, grade das unidades da federação e
  busca nacional.
- Ficha de deputados federais e senadores: cota do ano por categoria, notas
  uma a uma com link oficial quando a fonte publicar, quem mais recebeu,
  comparação com a média da Casa e percentual do teto quando houver, período
  e data da coleta.
- Emendas por autor e destino, separando indicado, empenhado e pago.
  Emenda de bancada ou de comissão não é atribuída a um parlamentar.
- Painel leve de cada unidade da federação e link para o Cofre Aberto MS como
  estado-modelo.
- Presidência e Supremo Tribunal Federal.
- Índice de conferência por base, metodologia, correções datadas e arquivos
  CSV dos dados compilados.

Fora da V1: prefeituras, câmaras municipais, assembleias e governos estaduais
fora de Mato Grosso do Sul, custo do mandato somado e ranking puro de maior
gasto. Cobertura parcial é sempre declarada como parcial.

## Uso deste repositório

Este repositório é público para fins de transparência e auditoria: qualquer
pessoa pode ler o código e conferir como os dados são coletados e conferidos.
Isso **não** é uma licença aberta do código. Código, layout, textos, nome e
organização das páginas têm todos os direitos reservados — é proibido copiar,
modificar ou publicar este código ou o site, no todo ou em parte, inclusive
para montar outro site, sem autorização prévia e por escrito. Ver
[LICENSE.md](LICENSE.md).

O que é livre são os **dados compilados** (pasta `dados/`, incluindo
`site/dados/*.csv` gerados por `scripts/gerar_csvs.py`), sob CC BY 4.0: podem ser usados, copiados e
adaptados, inclusive em reportagens, pesquisas e trabalhos comerciais,
citando a fonte "Cofre Aberto Brasil", a fonte oficial de cada dado e a data
de acesso.

Bibliotecas de terceiros previstas têm licenças próprias; ver
[AVISOS.md](AVISOS.md).

## Fontes oficiais

Os dados vêm das fontes oficiais de cada órgão, sem intermediário. As bases
previstas para a V1 e para as etapas seguintes incluem:

| Dado | Fonte oficial |
|---|---|
| Deputados federais e cota parlamentar (CEAP) | Câmara dos Deputados (dados abertos) |
| Senadores e cota parlamentar (CEAPS) | Senado Federal (dados abertos) |
| Emendas parlamentares | Órgãos federais responsáveis pela execução orçamentária |
| Presidência da República | Presidência da República (dados e atos oficiais) |
| Supremo Tribunal Federal | Supremo Tribunal Federal |
| Contratações públicas (etapas seguintes) | Portal Nacional de Contratações Públicas (PNCP) |
| Contas municipais (etapas seguintes) | SICONFI / Tesouro Nacional |
| Eleitos e eleições (etapas seguintes) | Tribunal Superior Eleitoral (TSE) |
| Municípios e população (etapas seguintes) | Instituto Brasileiro de Geografia e Estatística (IBGE) |

Cada página e cada arquivo de dados deve indicar a fonte oficial, o período
coberto e a data da coleta. Etapa do gasto é sempre separada: indicado não é
empenhado, empenhado não é pago, e contrato não é pagamento.

## Regras de conferência e de linguagem

- **Conferência na fonte oficial**, registro a registro, com a soma
  confrontada com o total declarado pela fonte.
- **Divergência sempre visível**, sem tolerância: centavo conta. Divergência
  não é escondida, arredondada nem compensada.
- **"Não verificado" com motivo** quando a fonte não informa, está
  inacessível ou não permite fechar a conferência. Ausência de dado nunca
  vira zero.
- **"Problema na fonte"** para duplicidade ou inconsistência originada na
  própria fonte oficial, declarada como tal.
- **"Sinal de atenção"**, nunca acusação: alerta é regra objetiva aplicada
  igual para todos, com média, período e fonte ao lado, e canal de correção.
- **Sem dado pessoal indevido**: sem CPF; nome de servidor ou de sócio só com
  aprovação expressa; homônimo vira "não verificado".
- **Correção datada**: erro corrigido gera nota de correção com data.
- Nenhuma regra, fórmula ou teto é afrouxado para elevar nota de conferência.
  O peso de uma base mede a relevância do gasto, nunca a facilidade da
  conferência.

## Estrutura de pastas

```
cofre-aberto-brasil/
├── README.md        ← este arquivo
├── LICENSE.md       ← código reservado; dados CC BY 4.0
├── AVISOS.md        ← licenças de bibliotecas de terceiros
├── requirements.txt ← dependências Python
├── config/          ← configuração do projeto (sem segredos)
├── scripts/         ← coletores e gerador do site estático
├── dados/           ← dados coletados e compilados (JSON/CSV)
└── site/            ← site estático gerado (versionável por ora)
```

- `scripts/` — coletores que leem as fontes oficiais e gravam os dados, e o
  gerador que produz o HTML estático a partir de `dados/`.
- `dados/` — saída dos coletores e dados compilados, organizados por base,
  unidade da federação e ano quando aplicável.
- `site/` — HTML gerado. É gerado, mas versionável por ora; não é ignorado
  pelo `.gitignore`.
- `config/` — parâmetros e listas de configuração. Segredos nunca entram no
  repositório: credenciais ficam fora dele, em arquivo `.env` local ignorado
  pelo Git.

## Como rodar coletores e gerador

Pré-requisito: Python 3.

```bash
python3 -m pip install -r requirements.txt
```

Os coletores e o gerador ainda estão em construção nesta V1 local; à medida
que entrarem em `scripts/`, o fluxo é:

```bash
# 1. Coletar uma base da fonte oficial (grava em dados/)
python3 scripts/<coletor>.py

# 2. Gerar o site estático a partir de dados/ (grava em site/)
python3 scripts/<gerador>.py

# 3. Conferir localmente
python3 -m http.server 8000 --directory site
```

Regras ao rodar: coletor que falha mantém o dado anterior e registra a
falha — nunca apaga dado bom nem publica zero no lugar de ausência. Antes de
qualquer publicação, conferir divergências, itens "não verificado" e a data
da coleta de cada base.
