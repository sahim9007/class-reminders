const mod = await import("ttc-api");
const ttc = mod.ttc || (mod.default && mod.default.ttc) || mod.default;

const from = [41.673132, 44.862159]; // stop 1029
const to = [41.679174, 44.824742];   // stop 1386

const strip = (l) => {
  const { legPolyline, steps, ...rest } = l;
  return rest;
};

try {
  const plan = await ttc.plan({ from, to });
  for (const it of plan.itineraries || []) {
    console.log("== Total " + Math.round(it.duration / 60) + " min");
    for (const l of it.legs || []) {
      console.log("  " + l.mode + " " + Math.round((l.duration || 0) / 60) + " min");
      if (l.mode !== "WALK") {
        console.log("  " + JSON.stringify(strip(l)).slice(0, 500));
      }
    }
  }
} catch (e) {
  console.log("ERROR: " + e.message);
}
