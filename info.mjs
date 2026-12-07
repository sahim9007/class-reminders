const mod = await import("ttc-api");
const ttc = mod.ttc || (mod.default && mod.default.ttc) || mod.default;

const short = (x, n = 2500) => {
  const s = JSON.stringify(x);
  return s.length > n ? s.slice(0, n) + "...[cut]" : s;
};

async function tryIt(label, fn) {
  try {
    console.log("== " + label);
    console.log(short(await fn()));
  } catch (e) {
    console.log("== " + label + " ERROR: " + e.message);
  }
}

const stops = {};
for (const id of ["1029", "1386", "1466", "1369"]) {
  await tryIt("stop " + id, async () => {
    stops[id] = await ttc.stop(id);
    return stops[id];
  });
}

for (const id of ["1029", "1466"]) {
  await tryIt("routes at " + id, () => ttc.stopRoutes({ stopId: id }));
}

if (stops["1029"] && stops["1386"]) {
  await tryIt("plan 1029 to 1386", () =>
    ttc.plan({
      from: [stops["1029"].lat, stops["1029"].lon],
      to: [stops["1386"].lat, stops["1386"].lon],
    })
  );
}
