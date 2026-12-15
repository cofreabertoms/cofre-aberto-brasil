# Emendas parlamentares — base nacional

Fonte oficial: Portal da Transparência (CGU), arquivo de download em massa
(público, sem chave):
`https://portaldatransparencia.gov.br/download-de-dados/emendas-parlamentares/UNICO`

Coletor: `scripts/coletar_emendas.py` (adaptado do coletor do Cofre Aberto
MS, sem o filtro de MS e sem a lista de autores de MS). Página:
`scripts/gerar_emendas.py` gera `site/emendas/index.html` a partir de
`resumo.json`. Teste offline (fixture sintética, sem rede):
`python3 testes/test_coletar_emendas.py`.

## Estrutura

- `resumo.json` — estado/cobertura da base para o ICP: fonte, data da
  coleta (America/Campo_Grande), totais por etapa separados, contagens,
  destino por UF, maiores autores individuais, autores coletivos,
  favorecidos, divergências e itens "não verificado" com motivo.
- `<ano>/autores/<codigo>-<slug>.json` — um arquivo por autor individual:
  emendas do ano (número, tipo, localidade/UF/município/IBGE, função e
  subfunção), totais por etapa, por tipo e por UF de destino, e os maiores
  favorecidos dos pagamentos feitos no ano.
- `<ano>/coletivos/<codigo>-<slug>.json` — bancadas, comissões e relator,
  no mesmo formato. Autor coletivo nunca é atribuído a um parlamentar
  individual nem entra em ranking individual.
- `<ano>/favorecidos.json` — quem recebeu pagamento no ano, por favorecido
  (CNPJ quando houver; pessoa física e inscrição genérica agregadas por
  UF/município, sem nome e sem documento), com a divisão por autor.
- `<ano>/conferencia.json` — conferência linha a linha: soma bruta da
  fonte × soma gravada por autor, etapa a etapa, sem tolerância;
  duplicidade de código de emenda ("problema na fonte"), observações
  (ex.: pago maior que empenhado) e o confronto opcional com coleta
  anterior. Divergência fica registrada, nunca absorvida.

## Regras da base

- Etapas separadas, nunca somadas: indicado / empenhado / liquidado /
  pago / restos a pagar.
- **Indicado: não verificado.** O arquivo em massa da CGU publica
  empenhado/liquidado/pago/restos, mas não o valor indicado (dotação) por
  emenda. Entra como `null` com motivo, nunca zero nem cópia do empenhado.
- **Dois cortes, nunca somados:** (1) emendas do ano, por autor
  (`autores/`, `coletivos/`); (2) pagamentos feitos no ano, por favorecido
  (`favorecidos.json`), que inclui emendas de anos anteriores pagas no ano
  e autores sem emenda nova no ano.
- Sem CPF em nenhum arquivo. Só CNPJ de 14 dígitos é publicado. Nome de
  favorecido que coincide com o nome reservado do projeto é omitido
  (ficam CNPJ, destino e valores).
- O arquivo em massa não traz total declarado pela fonte: esse confronto é
  "não verificado" com motivo; a conferência é a recomputação das linhas.
- Linguagem: "sinal de atenção", nunca acusação. Ausência de dado é
  "não verificado" com motivo, nunca zero.

## Como rodar (local ou GitHub Actions)

```bash
pip install -r requirements.txt
python3 scripts/coletar_emendas.py --ano 2026
python3 scripts/gerar_emendas.py
```

Nenhuma variável de ambiente nem chave é necessária: o download é público.
Se um dia o confronto for feito pela API do Portal da Transparência, a
chave entra só pela variável de ambiente `PORTAL_TRANSPARENCIA_API_KEY`
(secret do workflow), nunca no código nem no repositório.

Opções do coletor: `--arquivo-local <zip>` (teste offline com ZIP já
baixado), `--confronto-json <arquivo>` (confronta totais por autor com
coleta anterior já conferida; divergência entra na conferência),
`--saida-dir <dir>`. Se o download falhar ou a fonte vier sem as tabelas
esperadas, o coletor sai com erro e não toca nos dados já gravados.
