export function createBenchNavigation(panel, end, endError, target, getFix, setRoute) {
  if (!panel) return null;
  const form = panel.querySelector("form");
  const input = form.querySelector("input");
  const status = panel.querySelector("[data-bench-nav-status]");
  const results = panel.querySelector("[data-bench-nav-results]");
  const clear = panel.querySelector("[data-bench-nav-clear]");
  const submit = form.querySelector("button");
  let transaction = 0;
  let active = false;
  let selection = null;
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

  function routeCandidates(place, fix) {
    const query = new URLSearchParams({
      origin: `${fix.position[1]},${fix.position[0]}`,
      destination: `${place.latitude},${place.longitude}`,
    });
    return api(`candidates?${query}`);
  }

  async function plan(place) {
    const current = inProgress("正在规划驾车路线…");
    const fix = getFix();
    if (!fix) {
      status.textContent = "等待实时 GNSS 定位";
      button("重试路线规划", () => plan(place));
      return;
    }
    try {
      const data = await routeCandidates(place, fix);
      if (current !== transaction) return;
      status.textContent = place.place_name;
      for (const route of data.candidates || []) {
        if (!(route.points?.length >= 2)) continue;
        const info = `${route.label} · ${(route.distance / 1000).toFixed(1)} 公里 · ${Math.ceil(route.duration / 60)} 分钟`;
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
            input.disabled = submit.disabled = clear.disabled = true;
            let delivered = false;
            try {
              await api("destination", {
                method: "POST", headers: {"Content-Type": "application/json"},
                body: JSON.stringify({...place, strategy: route.strategy, route_index: route.route_index}),
              });
              delivered = true;
              selection = route;
              results.replaceChildren();
              activate(place);
              end.focus({preventScroll: true});
              setRoute(route.points, true, place);
              status.textContent = "已显示所选路线 · 实时引导待接入";
            } catch (error) {
              status.textContent = error.message;
            } finally {
              control.disabled = false;
              clear.disabled = false;
              if (!delivered) input.disabled = submit.disabled = false;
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

  async function resetRoute(control) {
    control.disabled = true;
    endError.textContent = "";
    showControls();
    try {
      if (active) await api("destination", {method: "DELETE"});
      ++transaction;
      active = false;
      input.disabled = submit.disabled = false;
      selection = null;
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
            input.disabled = submit.disabled = true;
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
        const data = await routeCandidates(place, fix);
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
