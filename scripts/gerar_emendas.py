#!/usr/bin/env python3
"""Gera site/emendas/index.html a partir de dados/emendas/resumo.json.

Layout do Cofre Aberto MS, via scripts/layout.py (CSS/menu/pagina únicos);
aqui fica só o CSS_EXTRA de conteúdo desta página. Mostra o estado real
da base: etapas separadas (nunca somadas), indicado como "não verificado" com o motivo, bancada/comissão
separadas dos autores individuais e o corte de favorecidos rotulado como
pagamentos no ano. Não edita capa, sitemap nem README: a integração é do
coordenador.

Uso: python3 scripts/gerar_emendas.py
"""
import html
import json
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

RAIZ = Path(__file__).resolve().parent.parent
TZ = ZoneInfo("America/Campo_Grande")

sys.path.insert(0, str(RAIZ / "scripts"))
from layout import pagina  # noqa: E402

# Só o ajuste de conteúdo desta página; grade/cartão/tabela/aviso vêm do layout.
CSS_EXTRA = """
.grade{grid-template-columns:repeat(auto-fill,minmax(210px,1fr))}
"""


def brl(v):
    if v is None:
        return "não verificado"
    s = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{'-' if v < 0 else ''}R$ {s}"


def esc(t):
    return html.escape(str(t if t is not None else "—"))


def tabela_autores(autores):
    linhas = "".join(
        f'<tr><td>{esc(a["nome"])}</td><td class="valor">{a["totalEmendas"]}</td>'
        f'<td class="valor">{brl(a["totais"]["empenhado"])}</td>'
        f'<td class="valor">{brl(a["totais"]["pago"])}</td></tr>'
        for a in autores)
    return ('<table><thead><tr><th>Autor</th><th class="valor">Emendas</th>'
            '<th class="valor">Empenhado</th><th class="valor">Pago</th></tr>'
            f"</thead><tbody>{linhas}</tbody></table>")


def main():
    resumo = json.load(open(RAIZ / "dados/emendas/resumo.json", encoding="utf-8"))
    ano = resumo["ano"]
    g = resumo["etapas"]["geral"]
    ind = resumo["etapas"]["autoresIndividuais"]
    col = resumo["etapas"]["autoresColetivos"]
    c = resumo["contagens"]
    fav = resumo["favorecidosPagamentosNoAno"]
    coletado = resumo["coletadoEm"][:10].split("-")
    coletado_br = f"{coletado[2]}/{coletado[1]}/{coletado[0]}"
    hoje = datetime.now(TZ).strftime("%d/%m/%Y")

    tipos_rotulo = {
        "individual_definida": "Individual — finalidade definida",
        "individual_especial_pix": "Individual — transferência especial (Pix)",
        "bancada": "Bancada estadual", "comissao": "Comissão",
        "relator": "Relator", "outro": "Outro tipo na fonte",
    }
    linhas_tipos = "".join(
        f'<tr><td>{esc(tipos_rotulo.get(k, k))}</td>'
        f'<td class="valor">{brl(v["empenhado"])}</td>'
        f'<td class="valor">{brl(v["liquidado"])}</td>'
        f'<td class="valor">{brl(v["pago"])}</td></tr>'
        for k, v in resumo["etapas"]["porTipo"].items())
    linhas_uf = "".join(
        f'<tr><td>{esc("Sem UF na fonte (nacional/múltiplo)" if uf == "sem_uf_na_fonte" else uf)}</td>'
        f'<td class="valor">{brl(v["empenhado"])}</td>'
        f'<td class="valor">{brl(v["pago"])}</td></tr>'
        for uf, v in sorted(resumo["porUfDestino"].items(),
                            key=lambda kv: -kv[1]["pago"]))
    linhas_fav = "".join(
        f'<tr><td>{esc(x["nome"] or x["rotulo"])}'
        f'<br><span class="meta">{esc(x["municipio"] or "município não informado na fonte")}'
        f'{" / " + esc(x["uf"]) if x["uf"] else ""}'
        f'{" · CNPJ " + esc(x["cnpj"]) if x["cnpj"] else ""}</span></td>'
        f'<td class="valor">{x["pagamentos"]}</td>'
        f'<td class="valor">{brl(x["valorRecebidoNoAno"])}</td></tr>'
        for x in fav["maiores"])

    corpo = f"""
<p class="meta">Dinheiro público do Brasil inteiro, conferido na fonte oficial</p>
<h1>Emendas parlamentares em {ano}</h1>
<p class="nota">Base nacional coletada do arquivo de download em massa do Portal da
Transparência (CGU) em {coletado_br}: {c["emendasDoAno"]} emendas de {ano},
{c["autoresIndividuais"]} autores individuais e {c["autoresColetivos"]} autores
coletivos (bancadas e comissões). Cada etapa do gasto aparece separada:
emenda indicada não é emenda paga, e as etapas nunca são somadas entre si.</p>
<div class="grade">
<div class="cartao"><div class="num">{brl(g["empenhado"])}</div><div class="rot">empenhado nas emendas de {ano} (Brasil inteiro)</div></div>
<div class="cartao"><div class="num">{brl(g["liquidado"])}</div><div class="rot">liquidado nas emendas de {ano}</div></div>
<div class="cartao"><div class="num">{brl(g["pago"])}</div><div class="rot">pago nas emendas de {ano}</div></div>
<div class="cartao"><div class="num">não verificado</div><div class="rot">valor indicado (dotação) por emenda: {esc(resumo["etapas"]["indicadoMotivo"])}.</div></div>
</div>
<div class="aviso"><b>Como ler:</b> dos {brl(g["pago"])} pagos em emendas de {ano},
{brl(ind["pago"])} são de autores individuais e {brl(col["pago"])} de autores
coletivos (bancada/comissão). Emenda de bancada ou de comissão não é atribuída a
um parlamentar individual. Valor alto é sinal de atenção, não irregularidade:
a comparação pede período, média e destino ao lado.</div>

<h2>Por tipo de emenda</h2>
<table><thead><tr><th>Tipo</th><th class="valor">Empenhado</th><th class="valor">Liquidado</th><th class="valor">Pago</th></tr></thead><tbody>{linhas_tipos}</tbody></table>

<h2>Maiores autores individuais por valor pago</h2>
<p class="nota">Só autores individuais, emendas de {ano}. Empenhado e pago são
etapas diferentes e não se somam.</p>
{tabela_autores(resumo["maioresAutoresIndividuaisPorPago"])}

<h2>Autores coletivos (bancadas e comissões)</h2>
<p class="nota">Estes valores pertencem à bancada ou à comissão, não a um
parlamentar. Ficam fora do ranking individual.</p>
{tabela_autores(resumo["autoresColetivos"])}

<h2>Destino por UF (localidade da emenda)</h2>
<p class="nota">UF de aplicação do recurso como a fonte publica. Emenda nacional
ou de localidade múltipla entra como "sem UF na fonte", sem rateio inventado.</p>
<table><thead><tr><th>UF de destino</th><th class="valor">Empenhado</th><th class="valor">Pago</th></tr></thead><tbody>{linhas_uf}</tbody></table>

<h2>Quem mais recebeu pagamento em {ano}</h2>
<p class="nota">Corte diferente: pagamentos feitos em {ano}, incluindo emendas de
anos anteriores pagas no ano ({c["pagamentosFavorecidosNoAno"]} pagamentos,
{brl(fav["totalRecebidoNoAno"])} no total). Não somar com o pago das emendas de
{ano}: são cortes diferentes da mesma fonte. Favorecido pessoa física entra
agregado, sem nome e sem documento.</p>
<table><thead><tr><th>Favorecido</th><th class="valor">Pagamentos</th><th class="valor">Recebido em {ano}</th></tr></thead><tbody>{linhas_fav}</tbody></table>

<h2>Cobertura e limites, declarados</h2>
<div class="aviso">
<b>Coletado e conferido:</b> emendas de {ano} do Brasil inteiro, autor a autor,
com conferência linha a linha contra o arquivo oficial
({resumo["conferencia"]["divergencias"]} divergência(s) registrada(s) na
conferência da base).<br>
<b>Não verificado:</b> o valor indicado (dotação) por emenda, porque
{esc(resumo["etapas"]["indicadoMotivo"])}; e o total declarado pela fonte,
porque o arquivo em massa não traz um total declarado para confrontar — a
conferência é a recomputação das linhas, centavo a centavo, sem tolerância.
Divergência, quando aparece, fica visível na conferência, nunca ajustada.
</div>
"""
    rodape = (f"Fonte oficial: Portal da Transparência (CGU), download em massa de "
              f"emendas parlamentares, coleta de {coletado_br}. Página gerada em {hoje} "
              f"(America/Campo_Grande). Metodologia: conferência na fonte oficial, "
              f"divergência visível sem tolerância, ausência de dado é \"não verificado\" "
              f"com motivo, nunca zero. Gasto alto é sinal de atenção, não irregularidade.")
    html_pagina = pagina(f"Emendas parlamentares {ano}", corpo, rodape,
                         prefixo="../", ativo="emendas").replace(
                             "</style>", CSS_EXTRA + "</style>", 1)
    destino = RAIZ / "site/emendas/index.html"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(html_pagina, encoding="utf-8")
    print(f"OK: {destino.relative_to(RAIZ)} ({destino.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
