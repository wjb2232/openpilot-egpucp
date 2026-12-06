const ROUTE_PREFS = {less_toll: 14, avoid_highway: 13};

function routeInfo(route, pref, first) {
  const label = first && pref === "less_toll" && route.tolls != null ? "最低收费" : route.label;
  const toll = route.tolls == null ? "" : ` · 过路费 ¥${route.tolls}`;
  return `${label} · ${(route.distance / 1000).toFixed(1)} 公里 · ${Math.ceil(route.duration / 60)} 分钟${toll}`;
}

export function createBenchNavigation(panel, end, endError, target, getFix, setRoute) {
  if (!panel) return null;
  const form = panel.querySelector("form");
  const input = form.querySelector("input");
  const status = panel.querySelector("[data-bench-nav-status]");
  const results = panel.querySelector("[data-bench-nav-results]");
  const clear = panel.querySelector("[data-bench-nav-clear]");
  const submit = form.querySelector("button");
  const preference = panel.querySelector("[data-bench-nav-pref]");
  let transaction = 0;
  let active = false;
  let selection = null;
  let planningPlace = null;
  let destination = null;
  let checkedDestination = false;
  let nextPoll = 0;
  let nextRestore = 0;
  let liveRouteReceived = false;
  let visible = false;

  function showControls() {
    panel.hidden = !visible || active;
    end.hidden = !visible || !active;
    endError.hidden = end.hidden || !endError.textContent;
  }

  function activate(place) {
    destination = place;
    active = true;
    panel.open = false;
    endError.textContent = "";
    showControls();
  }

  async function api(name, options) {
    const response = await target.fetch("/api/navigation/" + name, {
      cache: "no-store", signal: target.AbortSignal.timeout(15_000), ...options,
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
    return data;
  }

  function button(text, handler) {
    const control = results.ownerDocument.createElement("button");
    control.type = "button";
    control.textContent = text;
    control.addEventListener("click", handler);
    results.append(control);
  }

  function inProgress(message) {
    results.replaceChildren();
    status.textContent = message;
    return ++transaction;
  }

  function routeCandidates(place, fix, pref) {
    const query = new URLSearchParams({
      origin: `${fix.position[1]},${fix.position[0]}`,
      destination: `${place.latitude},${place.longitude}`,
    });
    if (pref) query.set("pref", pref);
    return api(`candidates?${query}`);
  }

  async function plan(place) {
    planningPlace = place;
    if (selection) setRoute(null);
    selection = null;
    clear.hidden = false;
    const pref = preference.value;
    const current = inProgress("正在规划驾车路线…");
    const fix = getFix();
    if (!fix) {
      status.textContent = "等待实时 GNSS 定位";
      button("重试路线规划", () => plan(place));
      return;
    }
    try {
      const data = await routeCandidates(place, fix, pref);
      if (current !== transaction) return;
      status.textContent = place.place_name;
      const routes = (data.candidates || []).filter((route) => route.points?.length >= 2
        && (!pref || route.strategy === ROUTE_PREFS[pref]));
      if (pref === "less_toll") routes.sort((a, b) => (a.tolls ?? Infinity) - (b.tolls ?? Infinity));
      for (const [index, route] of routes.entries()) {
        const info = routeInfo(route, pref, index === 0);
        button(info, () => {
          if (active || clear.disabled) return;
          selection = route;
          destination = place;
          active = false;
          setRoute(route.points, false, place);
          clear.hidden = false;
          clear.textContent = "返回原车地图";
          status.textContent = info;
          results.querySelector("[data-start-nav]")?.remove();
          button("开始导航", async (event) => {
            const control = event.currentTarget;
            control.disabled = true;
            input.disabled = submit.disabled = clear.disabled = preference.disabled = true;
            let delivered = false;
            try {
              await api("destination", {
                method: "POST", headers: {"Content-Type": "application/json"},
                body: JSON.stringify({...place, strategy: route.strategy, route_index: route.route_index}),
              });
              delivered = true;
              selection = route;
              results.replaceChildren();
              activate({...place, strategy: route.strategy, route_index: route.route_index});
              end.focus({preventScroll: true});
              setRoute(route.points, true, place);
              status.textContent = "已显示所选路线 · 实时引导待接入";
            } catch (error) {
              status.textContent = error.message;
            } finally {
              control.disabled = false;
              clear.disabled = false;
              if (!delivered) input.disabled = submit.disabled = preference.disabled = false;
            }
          });
          results.lastElementChild.dataset.startNav = "";
        });
      }
      if (!results.childElementCount) status.textContent = "暂无可用路线";
    } catch (error) {
      if (current === transaction) status.textContent = error.message;
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const query = input.value.trim();
    if (query.length < 2) return;
    planningPlace = null;
    if (selection) setRoute(null);
    selection = destination = null;
    clear.hidden = true;
    const current = inProgress("正在搜索…");
    try {
      const data = await api(`search?${new URLSearchParams({q: query})}`);
      if (current !== transaction) return;
      status.textContent = data.results?.length ? "选择目的地" : "没有找到匹配的目的地";
      for (const place of data.results || []) button(place.place_name, () => plan(place));
    } catch (error) {
      if (current === transaction) status.textContent = error.message;
    }
  });
  preference.addEventListener("change", () => {
    if (planningPlace && !active && !clear.disabled) plan(planningPlace);
  });

  async function resetRoute(control) {
    control.disabled = true;
    endError.textContent = "";
    showControls();
    try {
      if (active) await api("destination", {method: "DELETE"});
      ++transaction;
      active = false;
      input.disabled = submit.disabled = preference.disabled = false;
      selection = null;
      planningPlace = null;
      destination = null;
      liveRouteReceived = false;
      nextRestore = 0;
      results.replaceChildren();
      status.textContent = "";
      clear.hidden = true;
      panel.open = false;
      showControls();
      setRoute(null);
      if (control === end && visible) panel.querySelector("summary").focus({preventScroll: true});
    } catch (error) {
      endError.textContent = "结束导航失败 · " + error.message;
      showControls();
    } finally {
      control.disabled = false;
    }
  }
  clear.addEventListener("click", () => resetRoute(clear));
  end.addEventListener("click", () => resetRoute(end));

  return {
    setVisible(next) {
      visible = next;
      showControls();
    },
    async refresh() {
      const now = target.performance.now();
      if (now < nextPoll) return;
      nextPoll = now + 5000;
      if (!checkedDestination) {
        const initial = transaction;
        try {
          const data = await api("destination");
          checkedDestination = true;
          if (!destination && data.destination && transaction === initial) {
            activate(data.destination);
            input.disabled = submit.disabled = preference.disabled = true;
            status.textContent = "正在恢复所选路线…";
          }
        } catch (_) {}
      }
      if (!active || !destination || end.disabled) return;
      const place = destination;
      const stillActive = () => active && destination === place && !end.disabled;
      try {
        const data = await api("active_route");
        const points = data.points;
        const end = points?.at(-1);
        if (stillActive() && points?.length >= 2 && end && Math.hypot(
          end[0] - place.longitude, end[1] - place.latitude) < .005) {
          setRoute(points, true, place);
          status.textContent = "已接入导航路线";
          liveRouteReceived = true;
          return;
        }
      } catch (_) {}
      if (!stillActive() || selection || liveRouteReceived || now < nextRestore) return;
      const fix = getFix();
      if (!fix) {
        status.textContent = "等待实时定位以恢复路线";
        return;
      }
      nextRestore = now + 30_000;
      try {
        const pref = Object.keys(ROUTE_PREFS).find((key) => ROUTE_PREFS[key] === place.strategy);
        const data = await routeCandidates(place, fix, pref);
        if (!stillActive()) return;
        selection = data.candidates?.find((route) => route.points?.length >= 2
          && route.strategy === place.strategy && route.route_index === place.route_index);
        if (selection) {
          setRoute(selection.points, true, place);
          status.textContent = "已恢复所选路线 · 实时引导待接入";
          return;
        }
      } catch (_) {}
      if (stillActive()) status.textContent = "暂时无法恢复所选路线，可结束后重新选路";
    },
  };
}
