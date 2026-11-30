/** @odoo-module */
import { Component, onMounted, onPatched, onWillStart, onWillUnmount, useRef, useState } from "@odoo/owl";
import { loadBundle } from "@web/core/assets";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

const THEMES = {
    ocean: ["#1d4ed8", "#0891b2", "#0e9384", "#6366f1", "#38bdf8", "#14b8a6", "#1e3a8a", "#7dd3fc", "#0f766e", "#a5b4fc"],
    sunset: ["#f97316", "#e11d48", "#f59e0b", "#db2777", "#fb7185", "#facc15", "#c2410c", "#be123c", "#fdba74", "#f472b6"],
    forest: ["#15803d", "#65a30d", "#0f766e", "#a3e635", "#166534", "#4d7c0f", "#34d399", "#047857", "#bef264", "#059669"],
    berry: ["#7c3aed", "#c026d3", "#db2777", "#6d28d9", "#e879f9", "#a855f7", "#be185d", "#8b5cf6", "#f0abfc", "#9333ea"],
    mono: ["#111827", "#374151", "#4b5563", "#6b7280", "#9ca3af", "#1f2937", "#d1d5db", "#52525b", "#a1a1aa", "#27272a"],
};

function fmt(value) {
    const n = Number(value) || 0;
    return n.toLocaleString(undefined, { maximumFractionDigits: Math.abs(n) >= 100 ? 0 : 2 });
}

// Draws the value above each bar / point when "Show values on chart" is ticked.
const valuePlugin = {
    id: "dspValues",
    afterDatasetsDraw(chart) {
        const ctx = chart.ctx;
        ctx.save();
        ctx.font = "600 11px sans-serif";
        ctx.fillStyle = "#374151";
        ctx.textAlign = "center";
        chart.data.datasets.forEach((ds, i) => {
            const meta = chart.getDatasetMeta(i);
            if (meta.hidden) {
                return;
            }
            meta.data.forEach((el, j) => {
                const v = ds.data[j];
                if (v === null || v === undefined || typeof v === "object") {
                    return;
                }
                const p = el.tooltipPosition();
                ctx.fillText(fmt(v), p.x, p.y - 6);
            });
        });
        ctx.restore();
    },
};

// Client action: one dashboard as a 12-column grid of KPI cards, gauges, tables and charts.
export class DspDashboard extends Component {
    static template = "dashboard_studio_pro.Dashboard";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.ai = useState({ open: false, question: "", busy: false, insights: [], chat: [], msg: "" });
        this.onKey = (ev) => {
            if (this.state.slide === null || !this.state.data) {
                return;
            }
            if (["ArrowRight", "PageDown", " "].includes(ev.key)) {
                this.slideGo(1);
            } else if (["ArrowLeft", "PageUp"].includes(ev.key)) {
                this.slideGo(-1);
            } else if (ev.key === "Escape") {
                this.slideStop();
            }
        };
        this.root = useRef("root");
        this.charts = [];
        const params = this.props.action?.params || {};
        this.state = useState({ list: [], id: params.dashboard_id || false, data: null, loading: true,
            opts: { preset: null, start: "", end: "", compare: false, filters: {} }, layout: false, full: false, slide: null });
        this.onFull = () => { this.state.full = !!document.fullscreenElement; };
        this.timer = null;
        this.fmt = fmt;
        onWillStart(async () => {
            await loadBundle("web.chartjs_lib");
            this.state.list = await this.orm.call("dsp.dashboard", "dsp_list", []);
            if (!this.state.id && this.state.list.length) {
                this.state.id = this.state.list[0].id;
            }
            await this.load();
        });
        this.version = 0;
        this.drawn = -1;
        onMounted(() => this.draw());
        onPatched(() => {
            if (this.drawn !== this.version) {
                this.draw();
            }
        });
        onMounted(() => {
            document.addEventListener("fullscreenchange", this.onFull);
            document.addEventListener("keydown", this.onKey);
        });
        onWillUnmount(() => {
            document.removeEventListener("fullscreenchange", this.onFull);
            document.removeEventListener("keydown", this.onKey);
            this.destroy();
            clearInterval(this.timer);
        });
    }

    async load() {
        this.state.loading = true;
        const o = this.state.opts;
        const options = { compare: o.compare, filters: o.filters, start: o.start, end: o.end };
        if (o.preset) {
            options.preset = o.preset;
        }
        this.state.data = this.state.id ? await this.orm.call("dsp.dashboard", "dsp_data", [[this.state.id]], { options }) : null;
        this.version++;
        if (this.state.data && !o.preset) {
            o.preset = this.state.data.preset;
        }
        this.state.loading = false;
        this.schedule();
    }

    schedule() {
        clearInterval(this.timer);
        const s = this.state.data?.auto_refresh;
        if (s) {
            this.timer = setInterval(() => this.load(), s * 1000);
        }
    }

    async onSelect(ev) {
        this.state.id = parseInt(ev.target.value) || false;
        Object.assign(this.state.opts, { preset: null, start: "", end: "", compare: false, filters: {} });
        await this.load();
    }

    async setOpt(key, value) {
        this.state.opts[key] = value;
        if (key === "preset" && value === "custom" && !(this.state.opts.start && this.state.opts.end)) {
            return;
        }
        await this.load();
    }

    async setFilter(id, value) {
        const f = { ...this.state.opts.filters };
        if (value) {
            f[id] = [parseInt(value)];
        } else {
            delete f[id];
        }
        this.state.opts.filters = f;
        await this.load();
    }

    options() {
        const o = this.state.opts;
        return { compare: o.compare, filters: o.filters, start: o.start, end: o.end, preset: o.preset };
    }

    slideStart() {
        this.state.slide = 0;
        this.version++;
        if (!document.fullscreenElement && this.root.el?.requestFullscreen) {
            this.root.el.requestFullscreen().catch(() => {});
        }
    }

    slideGo(step) {
        const n = this.state.data.items.length;
        this.state.slide = Math.min(n - 1, Math.max(0, this.state.slide + step));
        this.version++;
    }

    slideStop() {
        this.state.slide = null;
        this.version++;
        if (document.fullscreenElement) {
            document.exitFullscreen().catch(() => {});
        }
    }

    exportPng() {
        // one image: title + every card (charts as drawn, numbers as text), two per row
        const items = this.state.data.items;
        const W = 1600, cw = 770, ch = 380, gap = 20, cols = 2;
        const rows = Math.ceil(items.length / cols);
        const c = document.createElement("canvas");
        c.width = W;
        c.height = 90 + rows * (ch + gap);
        const ctx = c.getContext("2d");
        ctx.fillStyle = "#f4f6fb";
        ctx.fillRect(0, 0, c.width, c.height);
        ctx.fillStyle = "#111827";
        ctx.font = "700 30px sans-serif";
        ctx.fillText(this.state.data.name, gap, 52);
        items.forEach((item, i) => {
            const x = gap + (i % cols) * (cw + gap), y = 80 + Math.floor(i / cols) * (ch + gap);
            ctx.fillStyle = "#fff";
            ctx.fillRect(x, y, cw, ch);
            ctx.fillStyle = "#1f2937";
            ctx.font = "600 18px sans-serif";
            ctx.fillText(item.name, x + 18, y + 32);
            const cv = this.root.el.querySelector(`canvas[data-item="${item.id}"]`);
            if (cv && cv.width) {
                const r = Math.min((cw - 36) / cv.width, (ch - 60) / cv.height);
                ctx.drawImage(cv, x + 18, y + 48, cv.width * r, cv.height * r);
            } else {
                ctx.fillStyle = item.color || "#1d4ed8";
                ctx.font = "700 46px sans-serif";
                ctx.fillText(this.num(item, item.total), x + 18, y + 110);
            }
        });
        const a = document.createElement("a");
        a.href = c.toDataURL("image/png");
        a.download = `${this.state.data.name}.png`;
        a.click();
    }

    async aiChat() {
        const text = this.ai.msg.trim();
        if (!text || this.ai.busy) {
            return;
        }
        this.ai.chat.push({ role: "user", text });
        this.ai.msg = "";
        this.ai.busy = true;
        try {
            const res = await this.orm.call("dsp.dashboard", "dsp_ai_chat", [[this.state.id], this.ai.chat], { options: this.options() });
            this.ai.chat.push({ role: "assistant", text: res.answer });
            if (res.item) {
                this.notification.add(`Added "${res.item}" to the dashboard.`, { type: "success" });
                await this.load();
            }
        } catch (e) {
            this.ai.chat.push({ role: "assistant", text: e.data?.message || e.message || String(e) });
        } finally {
            this.ai.busy = false;
        }
    }

    openRecord(item, id) {
        if (!this.state.layout) {
            this.action.doAction({ type: "ir.actions.act_window", res_model: item.model, res_id: id, views: [[false, "form"]], target: "current" });
        }
    }

    heat(item, v) {
        const max = Math.max(1, ...item.series.flatMap((s) => s.values.map((x) => Number(x) || 0)));
        return `background: ${item.color}${Math.round(15 + (Number(v) || 0) / max * 220).toString(16).padStart(2, "0")}`;
    }

    async aiAsk() {
        if (!this.ai.question.trim() || this.ai.busy) {
            return;
        }
        this.ai.busy = true;
        try {
            const item = await this.orm.call("dsp.dashboard", "dsp_ai_item", [[this.state.id], this.ai.question]);
            this.notification.add(`Added "${item.name}" to the dashboard.`, { type: "success" });
            this.ai.question = "";
            await this.load();
        } catch (e) {
            this.notification.add(e.data?.message || e.message || String(e), { type: "danger" });
        } finally {
            this.ai.busy = false;
        }
    }

    async aiInsights() {
        this.ai.busy = true;
        try {
            this.ai.insights = await this.orm.call("dsp.dashboard", "dsp_ai_insights", [[this.state.id]], { options: this.options() });
        } catch (e) {
            this.notification.add(e.data?.message || e.message || String(e), { type: "danger" });
        } finally {
            this.ai.busy = false;
        }
    }

    exportXlsx() {
        window.location.href = `/dashboard/xlsx/${this.state.id}`;
    }

    print() {
        window.print();
    }

    templates() {
        this.action.doAction("dashboard_studio_pro.dsp_template_wizard_action");
    }

    edit() {
        this.action.doAction({ type: "ir.actions.act_window", res_model: "dsp.dashboard", res_id: this.state.id || false,
            views: [[false, "form"]], target: "current" });
    }

    // ------------------------------------------------------------ layout mode
    toggleLayout() {
        this.state.layout = !this.state.layout;
    }

    toggleFull() {
        const el = this.root.el;
        if (document.fullscreenElement) {
            document.exitFullscreen();
        } else if (el?.requestFullscreen) {
            el.requestFullscreen();
        }
    }

    async saveLayout() {
        const layout = this.state.data.items.map((i) => ({ id: i.id, width: i.width, height: i.height }));
        await this.orm.call("dsp.dashboard", "dsp_save_layout", [[this.state.id], layout]);
    }

    onDragStart(ev, item) {
        if (!this.state.layout) {
            return;
        }
        this.dragId = item.id;
        ev.dataTransfer.effectAllowed = "move";
        ev.dataTransfer.setData("text/plain", String(item.id));
    }

    onDragOver(ev, item) {
        if (!this.state.layout || this.dragId === undefined || this.dragId === item.id) {
            return;
        }
        ev.preventDefault();
        const items = this.state.data.items;
        const from = items.findIndex((i) => i.id === this.dragId);
        const to = items.findIndex((i) => i.id === item.id);
        if (from > -1 && to > -1) {
            const [moved] = items.splice(from, 1);
            items.splice(to, 0, moved);
            this.version++;
        }
    }

    async onDrop(ev) {
        if (!this.state.layout) {
            return;
        }
        ev.preventDefault();
        this.dragId = undefined;
        await this.saveLayout();
    }

    onResizeStart(ev, item) {
        ev.preventDefault();
        ev.stopPropagation();
        const grid = this.root.el.querySelector(".o_dsp_grid");
        const card = ev.target.closest(".o_dsp_card");
        const gridBox = grid.getBoundingClientRect();
        const top = card.getBoundingClientRect().top;
        const col = gridBox.width / 12;
        const W = [3, 4, 6, 8, 12];
        const H = [["s", 260], ["m", 360], ["l", 480]];
        const move = (e) => {
            const span = (e.clientX - card.getBoundingClientRect().left) / col;
            const w = W.reduce((a, b) => (Math.abs(b - span) < Math.abs(a - span) ? b : a));
            const h = H.reduce((a, b) => (Math.abs(b[1] - (e.clientY - top)) < Math.abs(a[1] - (e.clientY - top)) ? b : a))[0];
            if (w !== item.width || (item.type !== "kpi" && h !== item.height)) {
                item.width = w;
                if (item.type !== "kpi") {
                    item.height = h;
                }
                this.version++;
            }
        };
        const up = async () => {
            window.removeEventListener("pointermove", move);
            window.removeEventListener("pointerup", up);
            await this.saveLayout();
        };
        window.addEventListener("pointermove", move);
        window.addEventListener("pointerup", up);
    }

    async drill(item, index = null) {
        if (this.state.layout || item.error || item.source === "sql") {
            return;
        }
        const o = this.state.opts;
        const options = { compare: o.compare, filters: o.filters, start: o.start, end: o.end, preset: o.preset };
        const kw = { options };
        if (index !== null && item.keys) {
            kw.key = item.keys[index];
            kw.has_key = true;
        }
        const action = await this.orm.call("dsp.item", "dsp_drill", [[item.id]], kw);
        await this.action.doAction(action);
    }

    num(item, value) {
        return `${item.prefix || ""}${fmt(value)}${item.suffix || ""}`;
    }

    gaugePct(item) {
        return item.target ? Math.round((item.total / item.target) * 100) : 0;
    }

    share(item, value) {
        const sum = item.values.reduce((a, b) => a + (Number(b) || 0), 0);
        return sum ? Math.round((value / sum) * 1000) / 10 : 0;
    }

    destroy() {
        this.charts.forEach((c) => c.destroy());
        this.charts = [];
    }

    config2(item, palette) {
        const t = item.type;
        const s = item.series || [];
        const base = { responsive: true, maintainAspectRatio: false, animation: { duration: 600 },
            onClick: (evt, el) => { if (el.length && t !== "scatter") { this.drill(item, el[0].index); } },
            plugins: { legend: { display: t !== "radar" && t !== "scatter", position: "bottom" } } };
        const grid = { grid: { color: "rgba(0,0,0,.05)" }, ticks: { callback: (v) => fmt(v) } };
        if (t === "stacked") {
            return { type: "bar", plugins: item.show_values ? [valuePlugin] : [],
                data: { labels: item.labels, datasets: s.map((d, i) => ({ label: d.label, data: d.values, backgroundColor: palette[i % palette.length], borderRadius: 4 })) },
                options: { ...base, scales: { x: { stacked: true, grid: { display: false } }, y: { stacked: true, beginAtZero: true, ...grid } } } };
        }
        if (t === "multiline") {
            return { type: "bar", plugins: item.show_values ? [valuePlugin] : [],
                data: { labels: item.labels, datasets: [
                    { type: "bar", label: item.measure, data: item.values, backgroundColor: item.color + "cc", borderRadius: 6, yAxisID: "y" },
                    { type: "line", label: s[0]?.label, data: s[0]?.values || [], borderColor: palette[3], backgroundColor: palette[3], tension: 0.35, yAxisID: "y1" }] },
                options: { ...base, scales: { y: { beginAtZero: true, ...grid }, y1: { position: "right", beginAtZero: true, grid: { display: false } }, x: { grid: { display: false } } } } };
        }
        if (t === "scatter") {
            return { type: "scatter",
                data: { datasets: [{ label: item.measure, data: item.labels.map((l, i) => ({ x: item.values[i], y: s[0]?.values[i] || 0 })),
                    backgroundColor: item.color, pointRadius: 6 }] },
                options: { ...base, scales: { x: { title: { display: true, text: item.measure }, ...grid }, y: { title: { display: true, text: s[0]?.label || "" }, ...grid } },
                    plugins: { legend: { display: false }, tooltip: { callbacks: { label: (c) => ` ${item.labels[c.dataIndex]}: ${fmt(c.parsed.x)} / ${fmt(c.parsed.y)}` } } } } };
        }
        return { type: "radar", data: { labels: item.labels, datasets: [{ label: item.measure, data: item.values, backgroundColor: item.color + "33", borderColor: item.color, pointBackgroundColor: item.color }] },
            options: { ...base, scales: { r: { beginAtZero: true, ticks: { callback: (v) => fmt(v) } } } } };
    }

    config(item, palette) {
        if (["stacked", "multiline", "scatter", "radar"].includes(item.type)) {
            return this.config2(item, palette);
        }
        const multi = ["pie", "donut"].includes(item.type);
        const type = { area: "line", donut: "doughnut", hbar: "bar" }[item.type] || item.type;
        const fill = item.type === "area" ? item.color + "33" : item.type === "line" ? "transparent" : item.color + "cc";
        const valueAxis = { beginAtZero: true, ticks: { callback: (v) => fmt(v) }, grid: { color: "rgba(0,0,0,.05)" } };
        const labelAxis = { grid: { display: false } };
        return {
            type,
            plugins: item.show_values ? [valuePlugin] : [],
            data: { labels: item.labels, datasets: [{ label: item.measure, data: item.values,
                backgroundColor: multi ? item.labels.map((_, i) => palette[i % palette.length]) : fill,
                borderColor: multi ? "#fff" : item.color, borderWidth: 2, fill: item.type === "area", tension: 0.35,
                borderRadius: type === "bar" ? 6 : 0, pointRadius: type === "line" ? 3 : 0 }] },
            options: { responsive: true, maintainAspectRatio: false, animation: { duration: 600 }, indexAxis: item.type === "hbar" ? "y" : "x",
                onClick: (evt, elements) => { if (elements.length) { this.drill(item, elements[0].index); } },
                onHover: (evt, elements) => { evt.native.target.style.cursor = elements.length ? "pointer" : "default"; },
                cutout: item.type === "donut" ? "62%" : undefined,
                plugins: { legend: { display: multi, position: "right" },
                    tooltip: { callbacks: { label: (c) => ` ${c.label}: ${fmt(c.parsed?.y ?? c.parsed?.x ?? c.parsed)}` } } },
                scales: multi ? {} : item.type === "hbar" ? { x: valueAxis, y: labelAxis } : { y: valueAxis, x: labelAxis } },
        };
    }

    gauge(item) {
        const pct = Math.min(100, Math.max(0, this.gaugePct(item)));
        const color = pct >= 100 ? "#16a34a" : pct >= 60 ? item.color : "#f59e0b";
        return { type: "doughnut", data: { datasets: [{ data: [pct, 100 - pct], backgroundColor: [color, "#e5e7eb"], borderWidth: 0 }] },
            options: { responsive: true, maintainAspectRatio: false, rotation: -90, circumference: 180, cutout: "74%",
                plugins: { legend: { display: false }, tooltip: { enabled: false } }, animation: { duration: 800 } } };
    }

    draw() {
        this.drawn = this.version;
        this.destroy();
        if (!this.state.data || !this.root.el || !window.Chart) {
            return;
        }
        const palette = THEMES[this.state.data.theme] || THEMES.ocean;
        for (const item of this.state.data.items) {
            const canvas = this.root.el.querySelector(`canvas[data-item="${item.id}"]`);
            if (!canvas || item.error) {
                continue;
            }
            this.charts.push(new window.Chart(canvas, item.type === "gauge" ? this.gauge(item) : this.config(item, palette)));
        }
    }
}

registry.category("actions").add("dsp_dashboard", DspDashboard);
