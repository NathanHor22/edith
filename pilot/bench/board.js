// Desktop benchmark only. Identical workload in both WebView2 launchers.
(async () => {
  const start = performance.now();
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  const find = selector => document.querySelector(selector);
  const until = async check => {
    while (!check()) {
      if (performance.now() - start > 345000) throw Error("Desktop benchmark timed out");
      await sleep(10);
    }
  };
  const report = {width: innerWidth, height: innerHeight, scale: devicePixelRatio};
  window.stage = "host";
  await until(() => find(".host"));
  report.board = Date.now();
  window.stage = "reader";
  await until(() => find("#start:enabled") || find("#start[data-active=true]") || find(".open-index"));
  report.ready = Date.now();
  if (!find(".open-index")) find("#start:enabled")?.click();
  window.stage = "feed";
  const arrivals = {};
  await until(() => {
    const count = find(".open-index")?.textContent.match(/\d+/)?.[0];
    if (count && !arrivals[count]) arrivals[count] = Date.now();
    return count === "500";
  });
  if (Object.keys(arrivals).length > 5) report.arrivals = arrivals;
  report.first = Date.now();
  // Measure synchronous work through layout. Background WebViews can suppress paints.
  const sample = async (act, check) => {
    const t = performance.now();
    act();
    await Promise.resolve();
    if (!check()) await until(check);
    check().getBoundingClientRect();
    return +(performance.now() - t).toFixed(2);
  };
  const list = [], search = [], select = [], frames = [];
  let last, active = true;
  requestAnimationFrame(function tick(now) {
    if (!active) return;
    if (last) frames.push(+(now - last).toFixed(2));
    last = now;
    requestAnimationFrame(tick);
  });
  for (let i = 0; i <= 100; i++) {
    window.stage = "list " + i;
    const target = "Question " + (i + 1) + "?";
    const a = await sample(() => find(".open-index").click(), () => find("dialog[open] li button"));
    window.stage = "search " + i;
    const b = await sample(() => {
      const input = find("dialog input");
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, target);
      input.dispatchEvent(new Event("input", {bubbles:true}));
    }, () => find("dialog li button span")?.textContent === target && find("dialog li button"));
    const c = await sample(() => find("dialog li button").click(), () => find("dialog article"));
    if (find("dialog article span").textContent !== target) throw Error("Wrong question");
    if (i) { list.push(a); search.push(b); select.push(c); }
    window.stage = "close " + i;
    const dialog = find("dialog[open]");
    dialog.close();
    if (document.hidden) dialog.dispatchEvent(new Event("close"));
    await until(() => !find(".reader"));
    await sleep(8);
  }
  active = false;
  const stats = samples => {
    samples.sort((a,b) => a-b);
    return {n:samples.length, median:samples[Math.floor(samples.length/2)], p95:samples[Math.ceil(samples.length*.95)-1]};
  };
  return {...report, list:stats(list), search:stats(search), select:stats(select), raf:stats(frames)};
})().then(value => window.finishBenchmark(value), error => window.finishBenchmark({failed:String(error), stage:window.stage}));
