#!/usr/bin/env python3
"""Layout único do Cofre Aberto Brasil — o mesmo do Cofre Aberto MS.

Fonte única de CSS, menu lateral, rodapé com mapa do site e da função
pagina(). Nenhum gerador monta navegação própria: todos chamam pagina()
daqui (gerar_fichas.py re-exporta CSS/pagina para quem já importava dele).

Tokens, fontes e medidas medidos no painel do Cofre Aberto MS
(cofre-aberto-ms.html), unificados — as inconsistências entre superfícies
do MS não foram copiadas. Conteúdo e números não vivem aqui: só layout.
"""
import html

# Ícones SVG inline 16px, traço currentColor (cor vem do CSS do item).
def _icone(caminhos):
    return ('<svg class="icone" width="16" height="16" viewBox="0 0 24 24" fill="none" '
            'stroke="currentColor" stroke-width="2" stroke-linecap="round" '
            f'stroke-linejoin="round" aria-hidden="true">{caminhos}</svg>')


ICONES = {
    "capa": _icone('<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V21h14V9.5"/>'),
    "busca": _icone('<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>'),
    "deputados": _icone('<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.8-3.2 3.4-5 6.5-5s5.7 1.8 6.5 5"/>'
                        '<path d="M16 5.2a3.5 3.5 0 0 1 0 6.3M18.5 15.4c1.6.7 2.7 2.2 3 4.6"/>'),
    "senadores": _icone('<path d="M3 21h18M5 21v-8M9.5 21v-8M14.5 21v-8M19 21v-8"/>'
                        '<path d="m12 3 9 6H3z"/>'),
    "ranking": _icone('<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>'),
    "estados": _icone('<path d="M9 4 3 6v14l6-2 6 2 6-2V4l-6 2-6-2z"/><path d="M9 4v14M15 6v14"/>'),
    "ms": _icone('<path d="M12 21s-7-5.6-7-11a7 7 0 0 1 14 0c0 5.4-7 11-7 11z"/>'
                 '<circle cx="12" cy="10" r="2.6"/>'),
    "externo": _icone('<path d="M14 4h6v6M20 4 11 13"/><path d="M19 13.5V20a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h6.5"/>'),
    "emendas": _icone('<path d="M6 2h9l5 5v15H6z"/><path d="M14 2v6h6M9 13h6M9 17h6"/>'),
    "icp": _icone('<path d="M12 21a9 9 0 1 1 9-9"/><path d="M12 12l4.5-4.5"/><circle cx="12" cy="12" r="1.4"/>'),
    "dados": _icone('<path d="M12 3v12M7 10l5 5 5-5"/><path d="M4 17v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3"/>'),
    "presidencia": _icone('<path d="M3 21h18M4 18h16M6 18v-7M10 18v-7M14 18v-7M18 18v-7"/>'
                          '<path d="M12 3 2.5 8h19z"/>'),
    "stf": _icone('<path d="M12 3v18M8 21h8M12 6H5m7 0h7"/>'
                  '<path d="M5 6 2.5 12a3.5 3.5 0 0 0 5 0L5 6zM19 6l-2.5 6a3.5 3.5 0 0 0 5 0L19 6z"/>'),
    "metodologia": _icone('<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20V2H6.5A2.5 2.5 0 0 0 4 4.5z"/>'
                          '<path d="M4 19.5A2.5 2.5 0 0 0 6.5 22H20v-5"/>'),
    "municipios": _icone('<path d="M4 21V8l6-4v17M10 21V11l6-3v13M16 21h5M2 21h20"/>'
                         '<path d="M7 8h.01M7 12h.01M7 16h.01M13 12h.01M13 16h.01"/>'),
    "alertas": _icone('<path d="M12 3 2.5 20h19z"/><path d="M12 10v4M12 17.5h.01"/>'),
    "cobertura": _icone('<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>'),
    "explorar": _icone('<rect x="3" y="3" width="7" height="7" rx="1.5"/>'
                       '<rect x="14" y="3" width="7" height="7" rx="1.5"/>'
                       '<rect x="3" y="14" width="7" height="7" rx="1.5"/>'
                       '<path d="M17.5 14v7M14 17.5h7"/>'),
    "comparar": _icone('<path d="M8 3v18M8 7H4m4 4H4m4 4H4"/>'
                       '<path d="M16 3v18m0 4h4m-4-4h4m-4-4h4"/>'
                       '<path d="M4 7l-1.5-2M4 7l1.5-2M20 17l-1.5 2M20 17l1.5 2"/>'),
    "voos": _icone('<path d="M22 2 11 13"/><path d="M22 2 15 22l-4-9-9-4z"/>'),
    "equipes": _icone('<circle cx="12" cy="8" r="3.2"/>'
                      '<path d="M5.5 20c.7-3 3.4-4.7 6.5-4.7s5.8 1.7 6.5 4.7"/>'
                      '<path d="M4 10.5a3 3 0 0 1 2-4.6M20 10.5a3 3 0 0 0-2-4.6"/>'),
    "panorama": _icone('<rect x="2.5" y="5" width="19" height="14" rx="2"/>'
                       '<path d="m2.5 16 5.5-5 4 3.5L17 9l4.5 5"/>'
                       '<circle cx="17.5" cy="8.5" r="1.3"/>'),
    "bussola": _icone('<circle cx="12" cy="12" r="9"/>'
                      '<path d="m15.5 8.5-2 5-5 2 2-5z"/><circle cx="12" cy="12" r=".6"/>'),
    "favorecidos": _icone('<path d="M3 21h18M5 21V9l7-5 7 5v12"/>'
                          '<path d="M9.5 21v-5h5v5M12 9.5h.01"/>'),
    "cidades": _icone('<path d="M12 21s-6.5-5.2-6.5-10.2a6.5 6.5 0 0 1 13 0C18.5 15.8 12 21 12 21z"/>'
                      '<path d="M9.5 13.5v-4l2.5-1.2 2.5 1.2v4M11 13.5v-2h2v2"/>'),
    "estaduais": _icone('<path d="M4 21h16M6 21v-9M10 21v-9M14 21v-9M18 21v-9"/>'
                        '<path d="m12 3 8 5H4z"/><path d="M12 8v2"/>'),
    "executivo": _icone('<path d="M5 21V4"/><path d="M5 4c4-2 7 2 14 0v8c-7 2-10-2-14 0"/>'
                        '<path d="M3 21h7"/>'),
    "viagens-gov": _icone('<rect x="3" y="8" width="18" height="12" rx="2"/>'
                          '<path d="M9 8V6a3 3 0 0 1 6 0v2M3 13h18M10 13v2h4v-2"/>'),
    "salarios": _icone('<rect x="2.5" y="6" width="19" height="12" rx="2"/>'
                       '<circle cx="12" cy="12" r="2.8"/>'
                       '<path d="M6 9.5h.01M18 14.5h.01"/>'),
    "sobre": _icone('<circle cx="12" cy="12" r="9"/><path d="M12 11v5.5M12 7.5h.01"/>'),
    "duvidas": _icone('<circle cx="12" cy="12" r="9"/>'
                      '<path d="M9.6 9.3A2.6 2.6 0 1 1 12 12.6V14M12 17.2h.01"/>'),
    "quanto": _icone('<path d="M4 20h16"/><path d="M6 20v-6M11 20V9M16 20v-9M21 20V5"/>'
                     '<path d="m5 8 5-3 4 3 6-4"/>'),
    "roleta": _icone('<circle cx="12" cy="12" r="9"/>'
                     '<path d="M12 3v9l6.4 6.4M12 12 5.6 5.6M12 12h9"/>'
                     '<circle cx="12" cy="12" r="1.3"/>'),
}

# Menu único: (rótulo do grupo ou None, cor do grupo, itens).
# Item: (id do ativo, texto, destino relativo à raiz do site ou URL externa).
# Destino externo (http...) abre em nova aba; os demais recebem o prefixo
# da página ("", "../", "../../").
MENU = [
    (None, "#f5c842", [
        ("capa", "Capa", "index.html"),
        ("busca", "Busca", "busca/"),
        ("explorar", "Explore além da cota", "explore/"),
    ]),
    ("Parlamentares", "#3987e5", [
        ("deputados", "Deputados federais", "deputados/"),
        ("senadores", "Senadores", "senadores/"),
        ("ranking", "Ranking", "ranking/"),
        ("comparar", "Comparar", "comparar/"),
        ("voos", "Voos", "voos/"),
        ("equipes", "Equipes", "equipes/"),
        ("panorama", "Panorama", "panorama/"),
    ]),
    ("Estados", "#199e70", [
        ("estados", "Os 27 estados", "index.html#estados"),
        ("municipios", "Municípios", "municipios/"),
        ("estaduais", "Assembleias estaduais", "estaduais/"),
        ("ms", "Mato Grosso do Sul", "uf/ms/"),
        ("cofre-ms", "Cofre Aberto MS ↗", "https://cofreabertoms.com.br"),
    ]),
    ("Fiscalização", "#c98500", [
        ("emendas", "Emendas", "emendas/"),
        ("favorecidos", "Favorecidos", "favorecidos/"),
        ("cidades", "Minha cidade", "cidades/"),
        ("bussola", "Bússola de gastos", "bussola/"),
        ("alertas", "Alertas PNCP", "alertas/"),
        ("icp", "ICP por base", "icp/"),
        ("dados", "Dados abertos (CSV)", "dados/"),
    ]),
    ("Brasil", "#2bb3a3", [
        ("presidencia", "Presidência", "presidencia/"),
        ("executivo", "Executivo", "executivo/"),
        ("viagens-gov", "Viagens do governo", "viagens-gov/"),
        ("salarios", "Salários", "salarios/"),
        ("stf", "STF", "stf/"),
    ]),
    ("Sobre o projeto", "#7aa2c8", [
        ("sobre", "Sobre e metodologia", "sobre/"),
        ("metodologia", "Metodologia e ICP", "icp/"),
        ("duvidas", "Dúvidas", "duvidas/"),
        ("quanto", "Quanto custa em escala", "quanto/"),
        ("roleta", "Roleta", "roleta/"),
        ("cobertura", "Cobertura e limites", "index.html#cobertura"),
    ]),
]

CSS = """
:root{
--bg:#070910;--surface:#0f1117;--surface-2:#161a23;--surface-3:#1d2230;
--border:#232839;--border-soft:#1a1f2e;
--ink:#f0f3fa;--ink-soft:#8b95aa;--ink-faint:#454d60;--ink-caption:#6b7387;
--accent:#f5c842;--accent-soft:#251e08;--positive:#2dd4a0;--red:#ff5c5c;
--raio-1:8px;--raio-2:12px;--raio-3:18px;--raio-4:24px}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--ink);
font-family:Inter,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
font-size:14px;line-height:1.6}
a{color:var(--accent)}
.layout{display:flex;max-width:1380px;margin:0 auto;min-height:100vh}
/* ── lateral ── */
.lateral{width:232px;flex:0 0 232px;position:sticky;top:0;height:100vh;
display:flex;flex-direction:column;background:var(--surface);
border-right:1px solid var(--border);padding:24px 14px}
.marca{display:flex;align-items:center;gap:10px;padding:2px 10px 18px;
text-decoration:none;color:var(--ink)}
.marca .nome{font-family:Sora,Inter,sans-serif;font-weight:800;font-size:15px;
letter-spacing:.02em;line-height:1.15}
.marca .nome b{color:var(--accent);font-weight:800}
.marca .selo-br{margin-left:auto;background:var(--accent-soft);color:var(--accent);
font-family:Sora,Inter,sans-serif;font-weight:700;font-size:.68rem;
padding:2px 7px;border-radius:99px;letter-spacing:.06em}
.menu-botao{display:none}
.menu{flex:1;overflow-y:auto;min-height:0;padding-bottom:12px}
.menu .grupo-rotulo{font-size:.76rem;font-weight:700;text-transform:uppercase;
letter-spacing:.06em;padding:16px 10px 4px 12px}
.menu a.item{display:flex;align-items:center;gap:9px;font-size:.875rem;
font-weight:500;color:#8b95aa;text-decoration:none;padding:8px 10px;
border-radius:var(--raio-1)}
.menu a.item .icone{flex:0 0 16px;color:#6b7387}
.menu a.item:hover{background:color-mix(in srgb,var(--cor) 10%,transparent);color:var(--ink)}
.menu a.item.ativo{background:color-mix(in srgb,var(--cor) 18%,transparent);
color:#f0f3fa;box-shadow:inset 3px 0 0 var(--cor)}
.menu a.item.ativo .icone{color:#f5c842}
.status{margin-top:12px;background:#161a23;border:1px solid var(--border);
border-radius:var(--raio-2);padding:10px 12px;font-size:.7rem;
color:var(--ink-soft);line-height:1.55}
.status .ponto{color:var(--positive);animation:pulso 2s ease-in-out infinite}
@keyframes pulso{0%,100%{opacity:1}50%{opacity:.25}}
/* ── conteúdo ── */
.conteudo{flex:1;min-width:0;padding:28px 32px 72px}
main{min-width:0}
h1{font-family:Sora,Inter,sans-serif;font-weight:800;
font-size:clamp(1.6rem,4vw,2.3rem);line-height:1.15;margin:8px 0 10px}
h2{font-family:Sora,Inter,sans-serif;font-weight:700;font-size:1.2rem;
margin:34px 0 12px;scroll-margin-top:16px}
h3{font-family:Sora,Inter,sans-serif;font-weight:700;font-size:1rem;margin:24px 0 8px}
p{font-size:.93rem;color:var(--ink-soft);line-height:1.7}
.meta{color:var(--ink-caption);font-size:.85rem}
.nota{color:var(--ink-soft);font-size:.93rem;line-height:1.7}
.foto{width:96px;height:96px;border-radius:50%;object-fit:cover;
background:var(--surface-3);float:right;margin:0 0 12px 16px}
.cota{font-family:Sora,Inter,sans-serif;font-size:1.35rem;font-weight:700;
color:var(--ink);margin:18px 0}
.cota b{color:var(--accent);font-weight:800}
.grade{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));
gap:12px;margin:18px 0}
.cartao{background:#161a23;border:1px solid var(--border);
border-radius:var(--raio-2);padding:16px}
.cartao .num{font-family:Sora,Inter,sans-serif;font-weight:800;
font-size:1.45rem;line-height:1.2;color:var(--accent);overflow-wrap:anywhere}
.cartao .rot{color:var(--ink-soft);font-size:.85rem;line-height:1.55;margin-top:4px}
a.uf{display:block;text-decoration:none;color:var(--ink)}
a.uf:hover{border-color:var(--accent)}
a.uf.destaque,.cartao.destaque{border-color:var(--accent)}
.aviso{background:#251e08;border:1px solid rgba(245,200,66,.2);color:#e8d490;
border-radius:var(--raio-2);padding:16px 18px;line-height:1.7;font-size:.93rem;
margin:16px 0}
.aviso a{color:var(--accent)}
.barra{height:7px;background:#1d2230;border-radius:99px;overflow:hidden;margin:5px 0 12px}
.barra i{display:block;height:100%;border-radius:99px;
background:linear-gradient(90deg,#c98500,#f5c842)}
.linha{display:flex;justify-content:space-between;gap:16px;padding:8px 0;
border-bottom:1px solid var(--border-soft);font-size:.93rem;color:var(--ink-soft)}
.linha b{white-space:nowrap;font-family:"JetBrains Mono",ui-monospace,monospace;
font-weight:600;color:var(--accent)}
ul.lista{list-style:none;padding:0;margin:12px 0}
ul.lista li{padding:8px 0;border-bottom:1px solid var(--border-soft);
font-size:.93rem;color:var(--ink-soft);line-height:1.6}
table{width:100%;border-collapse:collapse;margin:12px 0 18px;font-size:.9rem}
th{font-size:.65rem;font-weight:700;text-transform:uppercase;
letter-spacing:.05em;color:#6b7387;background:#161a23;text-align:left;
padding:10px 16px;border-bottom:1px solid var(--border)}
td{padding:10px 16px;border-bottom:1px solid #1a1f2e;color:var(--ink-soft);
vertical-align:top}
td.valor,th.valor{text-align:right;white-space:nowrap}
td.valor{font-family:"JetBrains Mono",ui-monospace,monospace;color:var(--accent)}
.rolagem{overflow-x:auto}
code{background:var(--surface-2);padding:1px 6px;border-radius:6px;
font-family:"JetBrains Mono",ui-monospace,monospace;font-size:.85em}
/* ── rodapé com mapa do site ── */
footer{border-top:1px solid var(--border);padding:22px 0;margin-top:48px;
font-size:.78rem;color:#6b7387;line-height:1.7}
.mapa-site{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));
gap:18px;margin-bottom:20px}
.mapa-site .grupo-rotulo{font-size:.72rem;font-weight:700;text-transform:uppercase;
letter-spacing:.06em;margin-bottom:6px}
.mapa-site a{display:block;color:var(--ink-soft);text-decoration:none;padding:2px 0}
.mapa-site a:hover{color:var(--ink)}
footer .legal{color:var(--ink-caption)}
/* ── celular ── */
@media (max-width:900px){
.layout{flex-direction:column}
.lateral{width:100%;flex:none;height:auto;position:relative;
border-right:none;border-bottom:1px solid var(--border);padding:16px}
.marca{padding:0 2px 12px}
.menu-botao{display:flex;align-items:center;gap:9px;width:100%;
min-height:44px;padding:10px 12px;background:var(--surface-2);
border:1px solid var(--border);border-radius:var(--raio-1);
color:var(--ink);font:inherit;font-weight:600;cursor:pointer}
.menu{display:none;overflow:visible;padding-top:8px}
.lateral.aberta .menu{display:grid;grid-template-columns:1fr 1fr;gap:0 14px}
.status{display:none}
.conteudo{padding:20px 16px 48px}
table{display:block;overflow-x:auto;-webkit-overflow-scrolling:touch}
.rolagem table{display:table}
}
@media (max-width:640px){
h1{font-size:1.55rem}
h2{font-size:1.08rem;margin:26px 0 10px}
.grade{grid-template-columns:repeat(auto-fill,minmax(150px,1fr))}
.cartao{padding:13px}
.cartao .num{font-size:1.2rem}
.foto{width:72px;height:72px}
.cota{font-size:1.15rem}
.linha{flex-wrap:wrap}
td,th{padding:8px 10px}
}
"""

LOGO = ('<svg width="28" height="28" viewBox="0 0 24 24" fill="none" aria-hidden="true">'
        '<rect x="4" y="10" width="16" height="10" rx="2" fill="#f5c842"/>'
        '<path d="M8 10V7a4 4 0 0 1 7.8-1.3" stroke="#f5c842" stroke-width="2.4" '
        'stroke-linecap="round"/>'
        '<circle cx="12" cy="15" r="2" fill="#070910"/></svg>')

FONTES = ('<link rel="preconnect" href="https://fonts.googleapis.com">'
          '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
          '<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700'
          '&family=JetBrains+Mono:wght@400;600&family=Sora:wght@600;700;800&display=swap" '
          'rel="stylesheet">')

_JS_MENU = ("<script>document.querySelector('.menu-botao').addEventListener('click',function(){"
            "var l=document.querySelector('.lateral');var aberto=l.classList.toggle('aberta');"
            "this.setAttribute('aria-expanded',aberto);});</script>")


def esc(s):
    return html.escape(str(s if s is not None else ""), quote=True)


def _href(destino, prefixo):
    if destino.startswith(("http://", "https://")):
        return destino, ' target="_blank" rel="noopener"'
    return prefixo + destino, ""


def _menu(prefixo, ativo):
    partes = []
    for rotulo, cor, itens in MENU:
        partes.append('<div class="grupo">')
        if rotulo:
            partes.append(f'<div class="grupo-rotulo" style="color:{cor}">{esc(rotulo)}</div>')
        for item_id, texto, destino in itens:
            href, extra = _href(destino, prefixo)
            classe = "item ativo" if item_id == ativo else "item"
            atual = ' aria-current="page"' if item_id == ativo else ""
            icone = ICONES.get(item_id) or ICONES["externo"]
            partes.append(f'<a class="{classe}" style="--cor:{cor}" href="{esc(href)}"'
                          f'{extra}{atual}>{icone}<span>{esc(texto)}</span></a>')
        partes.append("</div>")
    return "".join(partes)


def _mapa_site(prefixo):
    partes = []
    for rotulo, cor, itens in MENU:
        links = []
        for _item_id, texto, destino in itens:
            href, extra = _href(destino, prefixo)
            links.append(f'<a href="{esc(href)}"{extra}>{esc(texto)}</a>')
        partes.append(f'<div><div class="grupo-rotulo" style="color:{cor}">'
                      f'{esc(rotulo or "Início")}</div>{"".join(links)}</div>')
    return f'<div class="mapa-site">{"".join(partes)}</div>'


def pagina(titulo, corpo, rodape, prefixo="", ativo=None):
    """Página completa: lateral com menu, conteúdo e rodapé com mapa.

    prefixo: caminho relativo até a raiz do site ("", "../", "../../").
    ativo: id do item do menu marcado como página atual (ver MENU).
    rodape: texto de fonte/coleta da página, mantido acima da linha legal.
    """
    return (
        '<!DOCTYPE html>\n<html lang="pt-BR"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>{esc(titulo)} — Cofre Aberto Brasil</title>{FONTES}'
        f'<style>{CSS}</style></head><body>'
        '<div class="layout">'
        '<aside class="lateral">'
        f'<a class="marca" href="{prefixo}index.html">{LOGO}'
        '<span class="nome"><b>COFRE</b> ABERTO<br>BRASIL</span>'
        '<span class="selo-br">BR</span></a>'
        '<button class="menu-botao" type="button" aria-expanded="false" '
        'aria-controls="menu-lateral">☰ Todas as seções</button>'
        f'<nav class="menu" id="menu-lateral" aria-label="Seções do site">'
        f'{_menu(prefixo, ativo)}</nav>'
        '<div class="status"><span class="ponto">●</span> Coleta diária ativa<br>'
        'Fonte oficial, conferência visível</div>'
        '</aside>'
        f'<div class="conteudo"><main>{corpo}</main>'
        f'<footer>{_mapa_site(prefixo)}<p>{rodape}</p>'
        '<p class="legal">© 2026 Cofre Aberto Brasil · dados sob CC BY 4.0, '
        'código e layout: todos os direitos reservados</p></footer>'
        '</div></div>'
        f'{_JS_MENU}</body></html>\n')
