"use strict";
// Pure selection. No request or profile leaves the device.
function chooseReading(rows, current, prefs, now, switchTopic = false) {
  const age = r => Math.max(0, (now - Date.parse(r.time)) / 36e5);
  const read = new Set(prefs.read);
  const omit = new Set(prefs.omit);
  const recent = new Set(prefs.recent);
  const ranked = [];
  for (const r of rows) {
    if (r.id === current?.id || read.has(r.id) || omit.has(r.id) ||
        current?.keys.some(key => r.keys.includes(key)) || !Number.isFinite(age(r))) continue;
    if (prefs.only && !r.tags.includes(prefs.only)) continue;
    const term = current?.terms.find(t => r.terms.includes(t));
    const link = current?.links.includes(r.id);
    const shared = current?.tags.find(t => t !== "世界" && r.tags.includes(t));
    const favorite = prefs.personal && r.tags.find(t => prefs.favorites.includes(t));
    const history = prefs.personal && r.tags.some(t => recent.has(t));
    const related = link || term || shared;
    const rank = (link ? 35 : term ? 27 : shared ? 14 : 0)
      + (favorite ? 15 : history ? 7 : 0) + ({S:15,A:11,B:5}[r.level] || 0)
      + Math.max(0, 10 - age(r)/8) + (current && current.kind !== r.kind ? 4 : 0)
      - (prefs.streak >= 2 && shared && !prefs.only ? 24 : 0)
      - (switchTopic && related ? 100 : 0);
    const reason = link ? "关联报道" : term ? "同样涉及" + term : shared ? "延伸阅读 · " + shared
      : favorite ? "关注领域 · " + favorite : history ? "近期阅读 · " + r.tags[0] : "换个话题 · " + r.tags[0];
    ranked.push({row:r,rank,reason});
  }
  return ranked.sort((a,b)=>b.rank-a.rank || Date.parse(b.row.time)-Date.parse(a.row.time));
}
if (typeof module !== "undefined") module.exports = chooseReading;

// Keep the recommendation order as the starting point. Look only within the
// next handful of choices for a different subject and a distinct photograph.
function discoveryOrder(rows, filtered=false){
  const pool=rows.slice(), result=[];
  while(pool.length){
    const recent=result.slice(-3);
    let best=-Infinity,index=0;
    for(let i=0;i<Math.min(pool.length,12);i++){
      const row=pool[i];
      const repeat=recent.some(prev=>prev.tags[0]===row.tags[0]);
      const duplicate=row.photo && recent.some(prev=>prev.photo===row.photo);
      const score=-i+(row.photo?5:0)+(row.thumb?1:0)-(duplicate?12:0)-
        (repeat&&!filtered?7:0)-(recent.at(-1)?.kind===row.kind?2:0);
      if(score>best){best=score;index=i}
    }
    result.push(pool.splice(index,1)[0]);
  }
  return result;
}
if(typeof module!=="undefined")module.exports.discoveryOrder=discoveryOrder;
