"""Minimal local web UI (Python standard library only, zero dependencies).

  python -m fearless_draft_lab.web [--port 8765]

Routes:
  /                     dashboard: pricing table, team picker, simulation
  /board                interactive human-vs-AI Fearless draft board
  /api/pricing          first-pick pricing JSON
  /api/scout?team=...   team tendency profile JSON
  /api/simulate?a=&b=&seed=   full Bo5 simulation JSON
  POST /api/session/new     {team_a, team_b, human_team, seed} -> session
  POST /api/session/select  {session, choice}  First Selection choice
  POST /api/session/act     {session, champion}  human ban/pick
  POST /api/session/next    {session}  start next game after a result
  GET  /api/session/state?session=...  full board state JSON
"""
from __future__ import annotations

import argparse
import html
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .champions import ChampionCatalog
from .engine import DraftError
from .interactive import SessionStore
from .players import PlayerBook
from .simulator import simulate_series
from .tendencies import TendencyEngine

TENDENCIES = TendencyEngine.load()
CATALOG = ChampionCatalog.load()
SESSIONS = SessionStore(TENDENCIES, CATALOG, PlayerBook.load())


def _options(selected: str) -> str:
    out = []
    for name in TENDENCIES.team_names():
        sel = " selected" if name == selected else ""
        out.append(f'<option value="{html.escape(name)}"{sel}>{html.escape(name)}</option>')
    return "".join(out)


def render_dashboard(a: str, b: str, seed: int) -> str:
    pricing_rows = "".join(
        f"<tr><td>Game {r['game']}</td><td>{r['first_pick_wins']}/{r['games']}</td>"
        f"<td>{r['rate']:.1%}</td><td>{r['ci95'][0]:.0%}–{r['ci95'][1]:.0%}</td>"
        f"<td>{r['edge_vs_coinflip_pp']:+.1f}pp</td></tr>"
        for r in TENDENCIES.first_pick_pricing())
    result = simulate_series(a, b, TENDENCIES, CATALOG, seed=seed)
    games_html = []
    for g in result["games"]:
        plan = g["pool_plan_before"]
        depth = " · ".join(
            f"{team}: " + ", ".join(f"{r['role']} {r['depth']}" for r in plan["teams"][team])
            for team in (a, b))
        games_html.append(
            f"<section class='game'><h3>Game {g['game']} — {html.escape(g['winner'])} wins</h3>"
            f"<p>Blue: {html.escape(g['blue'])} · First pick: {html.escape(g['first_pick'])} · "
            f"Unavailable at draft: {plan['total_unavailable_at_draft']} · "
            f"Runs out first: {html.escape(str(plan['runs_out_first'] or ('tie' if plan.get('runs_out_tie') else 'neither')))}</p>"
            f"<p class='depth'>{html.escape(depth)}</p>"
            f"<p><strong>{html.escape(a)}</strong> picks: {html.escape(', '.join(g['picks'][a]))}<br>"
            f"<strong>{html.escape(b)}</strong> picks: {html.escape(', '.join(g['picks'][b]))}</p>"
            f"<p>Model P({html.escape(g['win_probability']['slot_a_team'])} wins) = "
            f"{g['win_probability']['p_slot_a_wins']:.1%} · wasted bans: {g['wasted_bans']}</p></section>")
    fade = TENDENCIES.late_series_fade(a)
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Fearless Draft Lab</title>
<style>
body{{font-family:system-ui,sans-serif;margin:2rem auto;max-width:960px;padding:0 1rem;background:#0b1020;color:#e8ecf8}}
h1{{color:#7dd3fc}} table{{border-collapse:collapse}} td,th{{border:1px solid #334155;padding:.3rem .6rem}}
.game{{background:#111a33;border:1px solid #1e3a5f;border-radius:8px;padding:1rem;margin:1rem 0}}
.depth{{color:#fbbf24}} select,input,button{{padding:.4rem;border-radius:6px}}
small{{color:#94a3b8}}
</style></head><body>
<h1>Fearless Draft Lab</h1>
<p>Bo5 Fearless draft simulator + pool-depth planner + opponent tendency engine.
Built for the Cloud9 x JetBrains "Sky's The Limit" hackathon by Swarnnim Agnihotri.
Data: derived aggregates from 745 pro series / 1,739 games (GRID starter data, hackathon licence).</p>
<h2>First-pick pricing by game number</h2>
<table><tr><th>Game</th><th>First-pick wins</th><th>Rate</th><th>95% CI</th><th>Edge vs 50%</th></tr>
{pricing_rows}</table>
<p><small>Game 5's sample is small (30 games) — the interval shows it. The trend is the point:
first pick is worth more as Fearless shrinks the pool.</small></p>
<h2>Simulate a series</h2>
<form method="get">
<label>Team A <select name="a">{_options(a)}</select></label>
<label>Team B <select name="b">{_options(b)}</select></label>
<label>Seed <input name="seed" type="number" value="{seed}" size="5"></label>
<button type="submit">Simulate Bo5</button>
</form>
<p>{html.escape(a)} early (G1–3) {fade['early']['rate']:.1%} vs late (G4–5) {fade['late']['rate']:.1%}
— fade {fade['fade_pp']}pp. Pool-depth planning exists to close exactly this gap.</p>
<p><strong><a href="/board" style="color:#7dd3fc">Play the interactive draft board</a></strong> — draft a full Bo5 Fearless series against the AI with live per-player pool meters.</p>
<h2>{html.escape(a)} {result['score'][a]} – {result['score'][b]} {html.escape(b)}: {html.escape(result['series_winner'])} wins</h2>
{''.join(games_html)}
<p><small>{result['distinct_champions_played']} distinct champions played across the series.
JSON API: /api/pricing · /api/scout?team=Cloud9%20Kia · /api/simulate?a=...&amp;b=...&amp;seed=7</small></p>
</body></html>"""


def render_board() -> str:
    teams = "".join(f'<option value="{html.escape(n)}">{html.escape(n)}</option>'
                    for n in TENDENCIES.team_names())
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Fearless Draft Lab — Draft Board</title>
<style>
body{{font-family:system-ui,sans-serif;margin:1.5rem auto;max-width:1100px;padding:0 1rem;background:#0b1020;color:#e8ecf8}}
h1{{color:#7dd3fc}} h2{{color:#93c5fd}} select,input,button{{padding:.4rem;border-radius:6px;margin:.2rem}}
.cols{{display:grid;grid-template-columns:1fr 1fr;gap:1rem}}
.card{{background:#111a33;border:1px solid #1e3a5f;border-radius:8px;padding:1rem;margin:.6rem 0}}
.champs{{display:flex;flex-wrap:wrap;gap:.3rem;max-height:320px;overflow:auto}}
.champ{{padding:.25rem .5rem;border:1px solid #334155;border-radius:6px;cursor:pointer;font-size:.85rem}}
.champ:hover{{border-color:#7dd3fc}} .champ.fearless,.champ.banned,.champ.picked,.champ.disabled{{opacity:.35}}
.champ.fearless{{border-color:#f87171}} .meter{{height:10px;background:#1e293b;border-radius:5px}}
.meter>div{{height:10px;border-radius:5px;background:#38bdf8}} .thin>div{{background:#fbbf24}} .crit>div{{background:#f87171}}
#log{{max-height:220px;overflow:auto;font-size:.85rem}} .err{{color:#f87171}} small{{color:#94a3b8}}
</style></head><body>
<h1>Fearless Draft Lab — Draft Board</h1>
<p>Draft a full Bo5 Fearless series against the AI. Illegal picks are blocked with the
official reason; wasted bans are flagged. <a href="/" style="color:#7dd3fc">Back to dashboard</a></p>
<div class="card">
<label>Your team <select id="human">{teams}</select></label>
<label>Opponent <select id="ai">{teams}</select></label>
<label>Seed <input id="seed" type="number" value="7" size="5"></label>
<button onclick="newSession()">Start series</button>
<span id="status"></span>
</div>
<div id="board"></div>
<script>
let SID=null, STATE=null;
async function api(path, body) {{
  const r = await fetch(path, {{method:'POST', headers:{{'Content-Type':'application/json'}}, body: JSON.stringify(body)}});
  return {{status: r.status, data: await r.json()}};
}}
async function newSession() {{
  const human=document.getElementById('human').value, ai=document.getElementById('ai').value;
  const seed=parseInt(document.getElementById('seed').value||'7');
  const {{data}} = await api('/api/session/new', {{team_a:human, team_b:ai, human_team:human, seed}});
  SID=data.session; STATE=data.state; render();
}}
async function select(choice) {{
  const {{data}} = await api('/api/session/select', {{session:SID, choice}});
  STATE=data.state||data; render(data.error);
}}
async function act(champ) {{
  const {{status, data}} = await api('/api/session/act', {{session:SID, champion:champ}});
  STATE=data.state; render(status===400 ? data.error : null);
}}
async function nextGame() {{
  const {{data}} = await api('/api/session/next', {{session:SID}});
  STATE=data.state||data; render();
}}
function meter(depth, max) {{
  const cls = depth<=1?'crit':depth<=3?'thin':'';
  const pct = Math.min(100, depth/Math.max(max,1)*100);
  return `<div class="meter ${{cls}}"><div style="width:${{pct}}%"></div></div>`;
}}
function render(err) {{
  const s=STATE; if(!s) return;
  const el=document.getElementById('board');
  let h=`<div class="card"><h2>${{s.teams[0]}} ${{s.score[s.teams[0]]}} – ${{s.score[s.teams[1]]}} ${{s.teams[1]}} · Game ${{s.game_number}}</h2>`;
  if (err) h+=`<p class="err">${{err}}</p>`;
  if (s.series_winner) h+=`<p><strong>Series winner: ${{s.series_winner}}</strong></p>`;
  if (s.phase==='selection' && s.selection_prompt) {{
    h+=`<p>${{s.selection_prompt.text}}</p><p><small>${{s.selection_prompt.advice}}</small></p>`;
    h+=s.selection_prompt.options.map(o=>`<button onclick="select('${{o}}')">${{o.replace('_',' ')}}</button>`).join('');
  }}
  if (s.phase==='game_over' && s.last_game_result) {{
    const r=s.last_game_result;
    h+=`<p><strong>Game ${{r.game}}: ${{r.winner}} wins</strong> (model: ${{r.win_probability.slot_a_team}} ${{(r.win_probability.p_slot_a_wins*100).toFixed(1)}}%).</p><button onclick="nextGame()">Next game</button>`;
  }}
  h+='</div>';
  if (s.blue) h+=`<div class="card"><p>Blue: ${{s.blue}} · Red: ${{s.red}} · First pick: ${{s.first_pick}} · Unavailable at draft: ${{s.total_unavailable_at_draft}}</p>
  <p><strong>${{s.teams[0]}}</strong> picks: ${{(s.picks[s.teams[0]]||[]).join(', ')||'—'}}<br>
  <strong>${{s.teams[1]}}</strong> picks: ${{(s.picks[s.teams[1]]||[]).join(', ')||'—'}}<br>
  Bans: ${{Object.entries(s.bans).map(([t,b])=>t+': '+(b.join(', ')||'—')).join(' · ')}}</p>
  <p><small>Fearless-banned (${{s.fearless_banned.length}}): ${{s.fearless_banned.join(', ')||'none yet'}}</small></p></div>`;
  // Pool meters
  h+='<div class="cols">';
  for (const t of s.teams) {{
    h+=`<div class="card"><h2>${{t}} pool depth</h2>`;
    const pp = s.player_plan && s.player_plan.teams[t];
    if (pp) {{
      for (const row of pp) h+=`<p>${{row.player}} (${{row.role}}): ${{row.depth}} left ${{row.exhaustion_game?`· runs out G${{row.exhaustion_game}}`:''}}</p>${{meter(row.depth,10)}}<p><small>${{row.remaining.join(', ')||'none'}}</small></p>`;
    }} else {{
      for (const row of s.pool_plan.teams[t]) h+=`<p>${{row.role}}: ${{row.depth}} left</p>${{meter(row.depth,10)}}`;
    }}
    h+='</div>';
  }}
  h+='</div>';
  if (s.current_action && s.current_action.human_turn) {{
    h+=`<div class="card"><h2>Your ${{s.current_action.kind}}</h2>
    <input id="q" placeholder="Search champions..." oninput="filterChamps()">
    <button onclick="act(null)">No ban (pass)</button>
    <div class="champs" id="champs">` +
    s.champions.map(c=>`<span class="champ ${{c.status}}" data-name="${{c.name.toLowerCase()}}" title="${{c.role}}${{c.block_reason?' — '+c.block_reason:''}}" onclick="act('${{c.name.replace(/'/g,"\\\\'")}}')">${{c.name}}</span>`).join('') +
    `</div><p><small>Red-outlined = Fearless-banned. Clicking a blocked champion on a pick shows the official reason; on a ban it spends the ban (wasted).</small></p></div>`;
  }} else if (s.current_action) {{
    h+=`<div class="card"><p>AI is drafting...</p></div>`;
  }}
  h+=`<div class="card"><h2>Log</h2><div id="log">` + s.log.map(e=>`<div>${{e.text}}</div>`).join('') + `</div></div>`;
  el.innerHTML=h;
  const log=document.getElementById('log'); if(log) log.scrollTop=log.scrollHeight;
}}
function filterChamps() {{
  const q=document.getElementById('q').value.toLowerCase();
  document.querySelectorAll('.champ').forEach(el=>el.style.display=el.dataset.name.includes(q)?'':'none');
}}
document.getElementById('human').value='Cloud9 Kia';
document.getElementById('ai').value='FlyQuest';
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # quiet
        pass

    def _send(self, body: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, payload: dict, status: int = 200) -> None:
        self._send(json.dumps(payload, indent=2).encode(), "application/json", status)

    def _read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            raise DraftError("invalid Content-Length header") from None
        if not 0 <= length <= 65536:
            raise DraftError(f"Content-Length {length} out of range (0..65536)")
        raw = self.rfile.read(length) if length else b"{}"
        return json.loads(raw.decode("utf-8") or "{}")

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        try:
            body = self._read_json()
            if parsed.path == "/api/session/new":
                seed = body.get("seed", 7)
                if type(seed) is not int:
                    raise DraftError("seed must be an integer")
                priority_first = body.get("human_priority_first", True)
                if type(priority_first) is not bool:
                    raise DraftError("human_priority_first must be a boolean")
                sid, session = SESSIONS.create(
                    body["team_a"], body["team_b"], body["human_team"],
                    seed=seed,
                    fearless_mode=body.get("fearless_mode", "full"),
                    selection_mode=body.get("selection_mode", "first_selection"),
                    human_priority_first=priority_first)
                self._send_json({"session": sid, "state": session.state()})
            elif parsed.path == "/api/session/select":
                session = SESSIONS.get(body["session"])
                self._send_json({"state": session.select(body["choice"])})
            elif parsed.path == "/api/session/act":
                session = SESSIONS.get(body["session"])
                result = session.act(body.get("champion"))
                self._send_json(result, 400 if "error" in result else 200)
            elif parsed.path == "/api/session/next":
                session = SESSIONS.get(body["session"])
                self._send_json({"state": session.next_game()})
            else:
                self._send_json({"error": f"unknown route {parsed.path}"}, 404)
        except (DraftError, KeyError, ValueError) as exc:
            self._send_json({"error": str(exc)}, 400)
        except Exception as exc:  # never crash the server
            self._send_json({"error": str(exc)}, 500)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        q = parse_qs(parsed.query)
        try:
            if parsed.path == "/api/pricing":
                self._send(json.dumps(TENDENCIES.first_pick_pricing(), indent=2).encode(),
                           "application/json")
            elif parsed.path == "/api/scout":
                team = q.get("team", ["Cloud9 Kia"])[0]
                payload = {"team": team, "profile": TENDENCIES.team(team),
                           "late_series_fade": TENDENCIES.late_series_fade(team),
                           "predicted_picks_g4": TENDENCIES.predict_picks(team, 4)}
                self._send(json.dumps(payload, indent=2).encode(), "application/json")
            elif parsed.path == "/api/simulate":
                a = q.get("a", ["Cloud9 Kia"])[0]
                b = q.get("b", ["FlyQuest"])[0]
                seed = int(q.get("seed", ["7"])[0])
                self._send(json.dumps(simulate_series(a, b, TENDENCIES, CATALOG, seed=seed),
                                      indent=2).encode(), "application/json")
            elif parsed.path == "/api/session/state":
                session = SESSIONS.get(q.get("session", [""])[0])
                self._send_json({"state": session.state()})
            elif parsed.path == "/api/players":
                team = q.get("team", ["Cloud9 Kia"])[0]
                book = SESSIONS.player_book
                lineup = book.lineup(team)
                payload = {"team": team, "lineup": lineup,
                           "players": {p: book.scout_player(p)
                                       for p in (lineup or {}).values()}}
                self._send_json(payload)
            elif parsed.path == "/board":
                self._send(render_board().encode(), "text/html; charset=utf-8")
            elif parsed.path.startswith("/api/"):
                self._send_json({"error": f"unknown route {parsed.path}"}, 404)
            else:
                a = q.get("a", ["Cloud9 Kia"])[0]
                b = q.get("b", ["FlyQuest"])[0]
                seed = int(q.get("seed", ["7"])[0])
                self._send(render_dashboard(a, b, seed).encode(), "text/html; charset=utf-8")
        except (DraftError, KeyError, ValueError) as exc:
            self._send_json({"error": str(exc)}, 400)
        except Exception as exc:  # surface errors as JSON, never crash the server
            self._send_json({"error": str(exc)}, 500)


def main() -> int:
    parser = argparse.ArgumentParser(prog="fearless-draft-lab-web")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Fearless Draft Lab UI at http://127.0.0.1:{args.port}/ (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
