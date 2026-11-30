# Job-auto Design System v5.0 — Precision Astrolabe & Spatial Views

> Persistent design-system memory for `Job-auto` (`frontend/`).
> Architecture: **Precision Astrolabe Orrery Home Hub + Vertical Sink/Rise Choreography + 6 Bespoke Domain-Tailored Spatial Views + Dual-Adaptive Mineral Drafting Backdrop**.
> Zero External CDN · Zero Google Fonts · Zero Telemetry.

---

## 1. Architectural Paradigm (v5.0)

1. **Precision Astrolabe Home Hub**:
   - Full-canvas elliptical orbital drafting field (3 concentric orbits, 24 radial tick marks, cardinal coordinates, and 6 curved Bezier arcs).
   - **Central Telemetry Core**: Dynamically reflects whichever satellite node is hovered (index, title, live metric, summary) while its curved Bezier arc illuminates.
   - **Magnetic Spotlight Interaction**: Cursor-tracked radial sheen, gentle magnetic pull, sibling dimming (`opacity: 0.42`), and crisp spring click feedback.
2. **Vertical Sink / Rise Choreography**:
   - Entering a module: Hub core + satellites sink down (`180ms`) → sub-view mounts with **only `← 返回入口`** in the top-left (`Esc` supported) and bespoke content blocks rising staggered from the bottom (`340ms`).
   - Returning: Sub-view blocks sink down (`180ms`) → Astrolabe Hub rises back (`320ms`).
3. **6 Distinct Spatial Views**:
   - `01 审阅台`: Curated Resume Lightbox (floating A4 PDF.js canvas + transparent AI match lens + bottom floating filmstrip deck & decision triggers).
   - `02 数据全景`: Signal Spectrum Strip + Intelligence Stream + Glass Inspector Slice (+ expandable ECharts trend drawer).
   - `03 投递管线`: 14-Day Deadline Horizon ruler + Horizontal Journey Tracks with clickable 4-node progress rails.
   - `04 复盘洞察`: Horizontal Flowing Conversion River + Stage Diagnostics + Magnetic Exclusion Keyword Tuning Console.
   - `05 消息中心`: Centered editorial vertical chronological Signal Stream.
   - `06 系统设置`: Centered Modular Instrument Console with 6 distinct real configuration panels (`AI 引擎`, `求职画像`, `筛选规则`, `企业背调`, `通知定时`, `外观主题`).

---

## 2. Dual-Adaptive Mineral Drafting Tokens

- **Dark Mode**: `--bg-canvas: #0B0E14`, `--bg-surface: #13161E`, `--orbit-stroke: rgba(164, 182, 224, 0.22)`, `--orbit-arc-active: #7C92D4`, `--accent: #687BB8`, `--emerald: #4B9B7E`, `--amber: #C49552`, `--rose: #C26B79`.
- **Light Mode**: `--bg-canvas: #E6EAF1` (elevated alabaster-slate drafting ground for crisp contrast with `#FFFFFF` cards and engraved orbital lines), `--bg-surface: #FFFFFF`, `--orbit-stroke: rgba(51, 68, 108, 0.30)`, `--orbit-arc-active: #3B4F86`, `--accent: #44588E`, `--emerald: #2F7A5F`, `--amber: #A47330`, `--rose: #AC4D5D`.
