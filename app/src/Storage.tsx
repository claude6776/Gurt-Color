import { useEffect, useState } from "react";
import { call, pick, size, StorageInfo } from "./api";
import { oops, say } from "./store";
import { Seg, Sheet, useSetting } from "./ui";

export default function Storage({ onClose }: { onClose: () => void }) {
  const [s, setS] = useState<StorageInfo | null>(null), [, setPlay] = useSetting("proxy", 720), [busy, setBusy] = useState(false);
  useEffect(() => { call("storage").then(setS).catch(oops); }, []);
  const put = async (k: object) => { try { setS(await call("storage_set", k)); } catch (e) { oops(e); } };
  if (!s) return <Sheet title="Storage" onClose={onClose}><span className="spin" /></Sheet>;
  const full = Math.min(1, s.used / (s.limit * 1e9));
  return <Sheet title="Storage" onClose={onClose}>
    <p>Playback copies make scrubbing smooth. They're quick to make again, so clearing them is always safe. Your footage and projects are never deleted.</p>
    <div className="prog"><i style={{ width: `${full * 100}%` }} /><span>{s.count ? `${size(s.used)} in ${s.count} ${s.count > 1 ? "copies" : "copy"}` : "Nothing stored"}</span><small>{size(s.free)} free on this drive</small></div>
    <div className="field"><small>Most space to use</small><Seg label="Limit" v={String(s.limit)} set={(v) => put({ limit: +v })} options={[["5", "5 GB"], ["10", "10 GB"], ["25", "25 GB"], ["50", "50 GB"]]} /></div>
    <div className="field"><small>Remove copies nobody has played for</small><Seg label="Expire" v={String(s.days)} set={(v) => put({ days: +v })} options={[["3", "3 days"], ["14", "2 weeks"], ["60", "2 months"], ["0", "Never"]]} /></div>
    <div className="field"><small>Size of new copies. Your camera's own small files are used first, when they're beside the clip.</small><Seg label="Playback size" v={String(s.height)} set={(v) => { put({ height: +v }); setPlay(+v); }} options={[["540", "540p, smallest"], ["720", "720p"], ["1080", "1080p"]]} /></div>
    <div className="field"><small>Kept in</small><button className="path" title={s.where} onClick={async () => { const [f] = await pick("folder"); if (f) put({ folder: f }); }}>{s.where}</button>{s.folder && <button className="plain" onClick={() => put({ folder: "" })}>Move back to the usual place</button>}</div>
    <div className="acts"><button disabled={busy || !s.count} onClick={async () => { setBusy(true); try { const r = await call<StorageInfo>("storage_clear"); setS(r); say(r.freed ? `Freed ${size(r.freed)}.` : "The copy on screen is in use, so it stays."); } catch (e) { oops(e); } setBusy(false); }}>Clear unused copies</button><button className="go" onClick={onClose}>Done</button></div>
  </Sheet>;
}
