#!/usr/bin/env python3
"""Gera site/emendas/index.html a partir de dados/emendas/resumo.json.

Identidade aprovada (azul-marinho #0B0D19/#121420 + dourado #F4C841), a
mesma da capa. Mostra o estado real da base: etapas separadas (nunca
somadas), indicado como "não verificado" com o motivo, bancada/comissão
separadas dos autores individuais e o corte de favorecidos rotulado como
pagamentos no ano. Não edita capa, sitemap nem README: a integração é do
coordenador.

Uso: python3 scripts/gerar_emendas.py
"""
import html
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

RAIZ = Path(__file__).resolve().parent.parent
TZ = ZoneInfo("America/Campo_Grande")

CSS = """
:root{--bg:#0B0D19;--bg2:#121420;--card:#171a2e;--line:#262b47;--txt:#f2f3f8;--mut:#a7abc0;--gold:#F4C841}
*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:var(--txt);background:linear-gradient(180deg,var(--bg),var(--bg2));min-height:100vh}
a{color:var(--gold)}header{display:flex;align-items:center;gap:12px;padding:18px 22px;border-bottom:1px solid var(--line)}
.logo{font-weight:900;letter-spacing:.04em;font-size:20px}.logo b{color:var(--gold)}
main{max-width:920px;margin:0 auto;padding:26px 18px 60px}
.meta{color:var(--mut)}h1{font-size:clamp(28px,5vw,44px);margin:8px 0 4px}
h2{margin:34px 0 10px;font-size:22px}
.nota{color:var(--mut);font-size:14px;line-height:1.65}
.aviso{border:1px solid var(--line);border-left:4px solid var(--gold);border-radius:12px;padding:16px 18px;background:#12152a;line-height:1.65}
footer{color:var(--mut);border-top:1px solid var(--line);padding:22px;line-height:1.7;font-size:14px}
.nav{margin-left:auto;display:flex;gap:16px;flex-wrap:wrap}.nav a{text-decoration:none;font-weight:600}
.grade{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:12px;margin:18px 0}
.cartao{border:1px solid var(--line);border-radius:14px;padding:16px;background:var(--card)}
.cartao .num{font-size:24px;font-weight:900;color:var(--gold)}
.cartao .rot{color:var(--mut);font-size:14px;line-height:1.5;margin-top:4px}
table{width:100%;border-collapse:collapse}td,th{padding:8px 6px;border-bottom:1px solid var(--line);text-align:left}
td.valor,th.valor{text-align:right;white-space:nowrap}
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

    pagina = f"""<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Emendas parlamentares {ano} — Cofre Aberto Brasil</title><style>{CSS}</style></head><body><header><svg width="26" height="26" viewBox="0 0 24 24" fill="none" aria-hidden="true"><rect x="4" y="10" width="16" height="10" rx="2" fill="#F4C841"/><path d="M8 10V7a4 4 0 0 1 7.8-1.3" stroke="#F4C841" stroke-width="2.4" stroke-linecap="round"/><circle cx="12" cy="15" r="2" fill="#0B0D19"/></svg><div class="logo"><a href="../index.html" style="color:inherit;text-decoration:none"><b>COFRE</b> ABERTO BRASIL</a></div><nav class="nav"><a href="../index.html">Capa</a><a href="../busca/">Busca</a><a href="../ranking/">Ranking</a><a href="../deputados/">Deputados</a><a href="../senadores/">Senadores</a><a href="./">Emendas</a></nav></header><main>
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
</main><footer>Fonte oficial: Portal da Transparência (CGU), download em massa de
emendas parlamentares, coleta de {coletado_br}. Página gerada em {hoje}
(America/Campo_Grande). Metodologia: conferência na fonte oficial, divergência
visível sem tolerância, ausência de dado é "não verificado" com motivo, nunca
zero. Gasto alto é sinal de atenção, não irregularidade.</footer></body></html>
"""
    destino = RAIZ / "site/emendas/index.html"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(pagina, encoding="utf-8")
    print(f"OK: {destino.relative_to(RAIZ)} ({destino.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
