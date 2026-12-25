import { memo, useEffect, useMemo, useRef, useState } from "react";
import { call, floats, Frame, LookInfo, save } from "./api";
import { paintSmall } from "./gl";
import { allLooks, changeLook, current, importLook, mineOf, oops, saveLook, tune, useStore } from "./store";
import { Icon, Menu, NameForm, useSetting } from "./ui";

const Card = memo(function Card({ look, on, best, fav, lut, f, renaming, setRenaming }: { look: LookInfo; on: boolean; best: boolean; fav: boolean; lut?: Float32Array; f?: Frame; renaming: boolean; setRenaming: (id: string | null) => void }) {
  const c = useRef<HTMLCanvasElement>(null);
  useEffect(() => { if (lut && f && c.current) paintSmall(c.current, f, lut, 17, 0, 200); }, [lut, f]);
  const pickIt = () => tune(`Look: ${look.name}`, (g) => ({ look: look.style.look, custom: look.style.custom, lut: look.style.lut, ...(look.mine ? { tweaks: look.style.tweaks } : {}) }));
  return <div className="look" data-on={on}><button className="main" aria-pressed={on} title={look.text} onClick={pickIt}><canvas ref={c} width={200} height={112} /><b>{look.name}</b><small>{best ? "Suggested" : look.mine ? look.text : "\u00a0"}</small></button>
    <button className="icon fav" aria-pressed={fav} aria-label={`Favorite ${look.name}`} onClick={() => changeLook(look.id, { favorite: !fav })}><Icon n="star" fill={fav} /></button>
    {look.mine && <Menu name={`Options for ${look.name}`} label={<Icon n="more" />}><button onClick={() => setRenaming(look.id)}>Rename</button><button onClick={() => changeLook(look.id, { copy: true })}>Duplicate</button><button onClick={async () => { const p = await save(look.name + ".gurtlook", "gurtlook"); if (p) call("look_export", { id: look.id, out: p }).catch(oops); }}>Export</button><button onClick={() => changeLook(look.id, { remove: true })}>Delete</button></Menu>}
    {renaming && <NameForm start={look.name} label="Rename" onDone={(n) => { if (n) changeLook(look.id, { name: n }); setRenaming(null); }} />}</div>;
});
export default function Looks() {
  const s = useStore((x) => x), clip = current(s), grade = clip?.grade;
  const [cat, setCat] = useSetting<string>("cat", "All"), [q, setQ] = useState(""), [luts, setLuts] = useState<Record<string, Float32Array>>({}), [naming, setNaming] = useState(false), [renaming, setRenaming] = useState<string | null>(null);
  const looks = useMemo(() => allLooks(s), [s.hello, s.library]); // eslint-disable-line
  const best = clip?.read?.ranked.slice(0, 3) ?? [], favs = s.library.favorites;
  const key = grade && JSON.stringify([grade.mode, grade.balance, grade.match, grade.fix, grade.trim, s.conversion, s.library.items]);
  useEffect(() => { if (!grade || !key) return; let live = true; const t = setTimeout(() => call("thumbs", { grade }).then((r) => { if (live) setLuts(Object.fromEntries(Object.entries(r.luts).map(([k, v]) => [k, floats(v as string)]))); }).catch(oops), 140); return () => { live = false; clearTimeout(t); }; }, [key]); // eslint-disable-line
  const rank = (l: LookInfo) => best.indexOf(l.id) + 1 || (l.mine ? 5 : 9);
  const list = looks.filter((l) => (cat === "All" || (cat === "Suggested" ? best.includes(l.id) : cat === "Favorites" ? favs.includes(l.id) : l.cat === cat)) && (!q || (l.name + l.text + l.cat).toLowerCase().includes(q.toLowerCase()))).sort((a, b) => rank(a) - rank(b));
  const cats = ["All", "Suggested", "Favorites", ...(s.library.items.length ? ["Mine"] : []), ...new Set(s.hello?.looks.map((l) => l.cat))];
  const active = grade && (mineOf(grade, s)?.id ?? grade.look), on = (l: LookInfo) => l.id === active;
  return <div className="looks"><div className="lbar"><div className="chips">{cats.map((c) => <button key={c} aria-pressed={cat === c} onClick={() => setCat(c)}>{c === "Mine" ? "My looks" : c}</button>)}</div><input id="look-search" type="search" placeholder="Search looks" value={q} onChange={(e) => setQ(e.target.value)} />
    {naming ? <NameForm label="Save" onDone={(n) => { if (n) saveLook(n); setNaming(false); }} /> : <><button disabled={!grade} onClick={() => setNaming(true)}>Save look</button><button title="A .cube LUT or a .gurtlook file" onClick={() => importLook()}>Import</button></>}</div>
    <div className="row">{list.map((l) => <Card key={l.id} look={l} on={on(l)} best={best.includes(l.id)} fav={favs.includes(l.id)} lut={luts[l.id]} f={clip?.thumb} renaming={renaming === l.id} setRenaming={setRenaming} />)}{!list.length && <p className="dim">{cat === "Favorites" ? "Star a look to keep it here." : "No looks match."}</p>}</div></div>;
}
