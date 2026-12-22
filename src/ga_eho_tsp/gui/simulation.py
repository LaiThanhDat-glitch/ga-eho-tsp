"""Tab mô phỏng từng bước / từng thế hệ đã chạy cho GUI GA-EHO-TSP."""

from dataclasses import dataclass
import tkinter as tk
from tkinter import ttk

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

from ..domain.models import IterationStat, RunResult, TSPProblem
from .plots import draw_route_step
from .theme import (
    COLORS,
    FONT_BODY_BOLD,
    FONT_CODE,
    FONT_SMALL,
    FONT_SMALL_BOLD,
)

SPEED_OPTIONS: tuple[tuple[str, int], ...] = (
    ("Chậm", 750),
    ("Vừa", 350),
    ("Nhanh", 130),
    ("Rất nhanh", 45),
)


@dataclass(frozen=True)
class SimulationStep:
    """Một mốc dữ liệu trong quá trình mô phỏng lại các thế hệ đã chạy."""

    stat: IterationStat
    route: tuple[int, ...] | None
    prev_route: tuple[int, ...] | None
    improved: bool
    delta_from_prev: float
    delta_from_start: float


def build_simulation_steps(
    result: RunResult,
    *,
    only_improvements: bool = False,
) -> list[SimulationStep]:
    """Chuyển lịch sử chạy của solver thành danh sách bước mô phỏng trực quan."""
    history = result.history
    if not history:
        return []

    raw_milestones = result.metadata.get("best_route_history")
    milestones: list[tuple[int, tuple[int, ...]]] = []
    if isinstance(raw_milestones, list):
        for item in raw_milestones:
            if isinstance(item, dict) and "iteration" in item and "route" in item:
                milestones.append((int(item["iteration"]), tuple(int(c) for c in item["route"])))
        milestones.sort(key=lambda pair: pair[0])

    initial_best = history[0].best_so_far
    steps: list[SimulationStep] = []
    milestone_idx = 0
    active_route: tuple[int, ...] | None = None
    last_distinct_route: tuple[int, ...] | None = None
    prev_best_so_far = initial_best

    for idx, stat in enumerate(history):
        while (
            milestone_idx + 1 < len(milestones)
            and milestones[milestone_idx + 1][0] <= stat.iteration
        ):
            milestone_idx += 1

        if milestones and milestones[milestone_idx][0] <= stat.iteration:
            route = milestones[milestone_idx][1]
        elif idx == len(history) - 1:
            route = tuple(result.best_route)
        else:
            route = active_route

        improved = idx > 0 and stat.best_so_far < prev_best_so_far - 1e-12
        delta_prev = stat.best_so_far - prev_best_so_far if idx > 0 else 0.0
        delta_start = stat.best_so_far - initial_best

        if route != active_route and active_route is not None:
            last_distinct_route = active_route
        prev_route = last_distinct_route if improved else None

        step = SimulationStep(
            stat=stat,
            route=route,
            prev_route=prev_route,
            improved=improved,
            delta_from_prev=delta_prev,
            delta_from_start=delta_start,
        )
        steps.append(step)
        active_route = route
        prev_best_so_far = stat.best_so_far

    if not only_improvements or len(steps) <= 2:
        return steps

    filtered = [
        step
        for idx, step in enumerate(steps)
        if idx == 0 or idx == len(steps) - 1 or step.improved
    ]
    return filtered


class SimulationTab(tk.Frame):
    """Tab mô phỏng từng bước / từng thế hệ với phát tự động, thanh trượt và bảng lịch sử."""

    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master, bg=COLORS.surface)
        self.problem: TSPProblem | None = None
        self.result: RunResult | None = None
        self.steps: list[SimulationStep] = []
        self.current_index: int = 0
        self.playing: bool = False
        self._play_after_id: str | None = None
        self._syncing_widgets: bool = False

        self._build_ui()
        self._set_controls_enabled(False)

    def _build_ui(self) -> None:
        # 1. Thanh điều khiển phát lại
        ctrl_bar = tk.Frame(self, bg=COLORS.surface)
        ctrl_bar.pack(fill="x", padx=6, pady=(6, 4))

        nav_box = tk.Frame(ctrl_bar, bg=COLORS.surface)
        nav_box.pack(side="left")

        self.btn_first = ttk.Button(
            nav_box, text="⏮", width=3, style="Secondary.TButton", command=self.first_step
        )
        self.btn_prev = ttk.Button(
            nav_box, text="◀", width=3, style="Secondary.TButton", command=self.prev_step
        )
        self.btn_play = ttk.Button(
            nav_box, text="▶ Phát", width=9, style="Primary.TButton", command=self.toggle_play
        )
        self.btn_next = ttk.Button(
            nav_box, text="▶", width=3, style="Secondary.TButton", command=self.next_step
        )
        self.btn_last = ttk.Button(
            nav_box, text="⏭", width=3, style="Secondary.TButton", command=self.last_step
        )
        for btn in (self.btn_first, self.btn_prev, self.btn_play, self.btn_next, self.btn_last):
            btn.pack(side="left", padx=2)

        opt_box = tk.Frame(ctrl_bar, bg=COLORS.surface)
        opt_box.pack(side="right")

        self.only_improve_var = tk.BooleanVar(value=False)
        self.only_improve_chk = ttk.Checkbutton(
            opt_box,
            text="Chỉ mốc cải thiện",
            variable=self.only_improve_var,
            command=self._on_filter_changed,
        )
        self.only_improve_chk.pack(side="left", padx=(0, 10))

        tk.Label(
            opt_box, text="Tốc độ:", font=FONT_SMALL, fg=COLORS.text_muted, bg=COLORS.surface
        ).pack(side="left", padx=(0, 4))

        self.speed_var = tk.StringVar(value="Vừa")
        self.speed_box = ttk.Combobox(
            opt_box,
            textvariable=self.speed_var,
            values=[name for name, _ in SPEED_OPTIONS],
            state="readonly",
            width=10,
        )
        self.speed_box.pack(side="left")

        # 2. Thanh trượt chọn thế hệ
        slider_bar = tk.Frame(self, bg=COLORS.surface)
        slider_bar.pack(fill="x", padx=8, pady=(0, 6))

        self.step_label_var = tk.StringVar(value="Chưa có dữ liệu mô phỏng")
        tk.Label(
            slider_bar,
            textvariable=self.step_label_var,
            font=FONT_SMALL_BOLD,
            fg=COLORS.text,
            bg=COLORS.surface,
        ).pack(side="left", padx=(0, 8))

        self.scale_var = tk.DoubleVar(value=0.0)
        self.scale = ttk.Scale(
            slider_bar,
            from_=0,
            to=1,
            orient="horizontal",
            variable=self.scale_var,
            command=self._on_scale_moved,
        )
        self.scale.pack(side="left", fill="x", expand=True)

        # 3. Phần nội dung chính: Trái = Đồ thị tuyến đường thế hệ, Phải = Thông số & Bảng thế hệ
        body = tk.Frame(self, bg=COLORS.surface)
        body.pack(fill="both", expand=True, padx=6)
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=2)
        body.rowconfigure(0, weight=1)

        # Cột trái: Biểu đồ tuyến đường tại thế hệ đang xem
        plot_frame = tk.Frame(
            body,
            bg=COLORS.surface,
            highlightbackground=COLORS.border,
            highlightthickness=1,
        )
        plot_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

        self.figure = Figure(figsize=(4.6, 3.6), dpi=90)
        self.canvas = FigureCanvasTkAgg(self.figure, master=plot_frame)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)

        # Cột phải: Thẻ số liệu thế hệ + Bảng lịch sử thế hệ
        side_frame = tk.Frame(body, bg=COLORS.surface)
        side_frame.grid(row=0, column=1, sticky="nsew")
        side_frame.rowconfigure(1, weight=1)
        side_frame.columnconfigure(0, weight=1)

        # Thẻ thông số thế hệ hiện tại
        stat_card = tk.Frame(
            side_frame,
            bg=COLORS.surface_variant,
            highlightbackground=COLORS.border,
            highlightthickness=1,
            padx=8,
            pady=6,
        )
        stat_card.grid(row=0, column=0, sticky="ew", pady=(0, 6))

        header_row = tk.Frame(stat_card, bg=COLORS.surface_variant)
        header_row.pack(fill="x", pady=(0, 4))

        self.stat_gen_var = tk.StringVar(value="Thế hệ: --")
        tk.Label(
            header_row,
            textvariable=self.stat_gen_var,
            font=FONT_BODY_BOLD,
            fg=COLORS.text,
            bg=COLORS.surface_variant,
        ).pack(side="left")

        self.stat_delta_var = tk.StringVar(value="")
        self.stat_delta_lbl = tk.Label(
            header_row,
            textvariable=self.stat_delta_var,
            font=FONT_SMALL_BOLD,
            fg=COLORS.success_text,
            bg=COLORS.surface_variant,
        )
        self.stat_delta_lbl.pack(side="right")

        self.stat_detail_var = tk.StringVar(
            value="Chạy GA hoặc EHO để mô phỏng từng thế hệ."
        )
        tk.Label(
            stat_card,
            textvariable=self.stat_detail_var,
            font=FONT_SMALL,
            fg=COLORS.text_muted,
            bg=COLORS.surface_variant,
            justify="left",
            anchor="w",
        ).pack(fill="x")

        # Bảng lịch sử các thế hệ (Treeview)
        table_frame = tk.Frame(
            side_frame,
            bg=COLORS.surface,
            highlightbackground=COLORS.border,
            highlightthickness=1,
        )
        table_frame.grid(row=1, column=0, sticky="nsew")

        columns = ("gen", "best", "mean", "evals", "delta")
        self.tree = ttk.Treeview(
            table_frame,
            columns=columns,
            show="headings",
            selectmode="browse",
        )
        self.tree.heading("gen", text="Thế hệ")
        self.tree.heading("best", text="Best")
        self.tree.heading("mean", text="Trung bình")
        self.tree.heading("evals", text="Evals")
        self.tree.heading("delta", text="Δ Best")

        self.tree.column("gen", width=52, anchor="center", stretch=False)
        self.tree.column("best", width=68, anchor="e")
        self.tree.column("mean", width=76, anchor="e")
        self.tree.column("evals", width=62, anchor="e")
        self.tree.column("delta", width=64, anchor="e")

        self.tree.tag_configure("improved", foreground=COLORS.success_text)

        tree_scroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=tree_scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        tree_scroll.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_selected)

        # 4. Thanh hiển thị Tour tại thế hệ đang xem
        tour_box = tk.Frame(
            self,
            bg=COLORS.surface_variant,
            highlightbackground=COLORS.border,
            highlightthickness=1,
            padx=8,
            pady=4,
        )
        tour_box.pack(fill="x", padx=6, pady=(6, 4))

        self.tour_var = tk.StringVar(value="Tour tại thế hệ đang xem sẽ hiển thị ở đây.")
        self.tour_lbl = tk.Label(
            tour_box,
            textvariable=self.tour_var,
            font=FONT_CODE,
            fg=COLORS.text,
            bg=COLORS.surface_variant,
            justify="left",
            wraplength=720,
            anchor="w",
        )
        self.tour_lbl.pack(fill="x")
        tour_box.bind(
            "<Configure>",
            lambda event: self.tour_lbl.configure(wraplength=max(300, event.width - 20)),
        )

    def _speed_ms(self) -> int:
        selected = self.speed_var.get()
        for name, ms in SPEED_OPTIONS:
            if name == selected:
                return ms
        return 350

    def _set_controls_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        for btn in (self.btn_first, self.btn_prev, self.btn_play, self.btn_next, self.btn_last):
            btn["state"] = state
        self.only_improve_chk["state"] = state
        self.speed_box["state"] = "readonly" if enabled else "disabled"
        self.scale["state"] = state

    def reset(self, problem: TSPProblem | None = None, message: str | None = None) -> None:
        """Đặt lại trạng thái mô phỏng khi đổi dataset hoặc bắt đầu lượt chạy mới."""
        self.stop_playback()
        self.problem = problem
        self.result = None
        self.steps = []
        self.current_index = 0
        self.tree.delete(*self.tree.get_children())
        self.step_label_var.set("Chưa có dữ liệu mô phỏng")
        self.stat_gen_var.set("Thế hệ: --")
        self.stat_delta_var.set("")
        self.stat_detail_var.set(message or "Chạy GA hoặc EHO để mô phỏng từng thế hệ.")
        self.tour_var.set("Tour tại thế hệ đang xem sẽ hiển thị ở đây.")
        self._syncing_widgets = True
        try:
            self.scale.configure(from_=0, to=1)
            self.scale_var.set(0.0)
        finally:
            self._syncing_widgets = False
        self._set_controls_enabled(False)

        if problem is not None:
            draw_route_step(
                self.figure,
                problem,
                None,
                title=f"{problem.name}  •  Mô phỏng thế hệ",
                empty_message=message or "Chưa có dữ liệu mô phỏng\n(Nhấn 'Chạy' để tạo lịch sử thế hệ)",
            )
        else:
            self.figure.clear()
        self.canvas.draw_idle()

    def load_result(self, problem: TSPProblem, result: RunResult) -> None:
        """Nạp kết quả chạy xong vào tab mô phỏng."""
        self.stop_playback()
        self.problem = problem
        self.result = result
        self._rebuild_steps(target_iteration=0)

    def _rebuild_steps(self, *, target_iteration: int | None = None) -> None:
        if self.result is None or self.problem is None:
            return
        self.steps = build_simulation_steps(
            self.result,
            only_improvements=self.only_improve_var.get(),
        )
        self.tree.delete(*self.tree.get_children())

        for idx, step in enumerate(self.steps):
            stat = step.stat
            delta_str = f"{step.delta_from_prev:+g}" if step.improved else "—"
            tags = ("improved",) if step.improved else ()
            self.tree.insert(
                "",
                "end",
                iid=str(idx),
                values=(
                    stat.iteration,
                    f"{stat.best_so_far:g}",
                    f"{stat.mean_fitness:.1f}",
                    f"{stat.evaluations:,}",
                    delta_str,
                ),
                tags=tags,
            )

        if not self.steps:
            self._set_controls_enabled(False)
            return

        self._set_controls_enabled(True)
        self._syncing_widgets = True
        try:
            self.scale.configure(from_=0, to=max(1, len(self.steps) - 1))
        finally:
            self._syncing_widgets = False

        next_idx = 0
        if target_iteration is not None:
            for idx, step in enumerate(self.steps):
                if step.stat.iteration <= target_iteration:
                    next_idx = idx
                else:
                    break
        self.show_step(next_idx)

    def _on_filter_changed(self) -> None:
        self.stop_playback()
        current_iter = (
            self.steps[self.current_index].stat.iteration
            if self.steps and 0 <= self.current_index < len(self.steps)
            else 0
        )
        self._rebuild_steps(target_iteration=current_iter)

    def _on_scale_moved(self, value: str) -> None:
        if self._syncing_widgets or not self.steps:
            return
        idx = max(0, min(len(self.steps) - 1, int(round(float(value)))))
        if idx != self.current_index:
            self.stop_playback()
            self.show_step(idx)

    def _on_tree_selected(self, _event: tk.Event) -> None:
        if self._syncing_widgets or not self.steps:
            return
        selected = self.tree.selection()
        if not selected:
            return
        idx = int(selected[0])
        if idx != self.current_index:
            self.stop_playback()
            self.show_step(idx)

    def show_step(self, index: int) -> None:
        """Hiển thị một bước mô phỏng cụ thể lên biểu đồ, bảng và thẻ thông số."""
        if not self.steps or self.problem is None or self.result is None:
            return
        index = max(0, min(len(self.steps) - 1, index))
        self.current_index = index
        step = self.steps[index]
        stat = step.stat
        total_iters = self.result.iterations_completed

        self.step_label_var.set(
            f"Thế hệ {stat.iteration} / {total_iters}  (Bước {index + 1}/{len(self.steps)})"
        )
        self.stat_gen_var.set(f"Thế hệ {stat.iteration}")

        if stat.iteration == 0:
            self.stat_delta_var.set("Khởi tạo")
            self.stat_delta_lbl.configure(fg=COLORS.text_muted)
        elif step.improved:
            self.stat_delta_var.set(f"★ Cải thiện {step.delta_from_prev:+g}")
            self.stat_delta_lbl.configure(fg=COLORS.success_text)
        else:
            self.stat_delta_var.set("Giữ nguyên best")
            self.stat_delta_lbl.configure(fg=COLORS.text_muted)

        initial_best = self.result.history[0].best_so_far if self.result.history else stat.best_so_far
        pct_gain = (
            100.0 * (initial_best - stat.best_so_far) / initial_best
            if initial_best > 0
            else 0.0
        )
        div_text = (
            f"{stat.population_diversity:.3f}"
            if stat.population_diversity is not None
            else "—"
        )
        self.stat_detail_var.set(
            f"Best toàn lịch sử: {stat.best_so_far:g} (giảm {pct_gain:.1f}%)\n"
            f"Best thế hệ này: {stat.best_current:g}  ·  TB: {stat.mean_fitness:.2f}\n"
            f"Evaluations: {stat.evaluations:,}  ·  Thời gian: {stat.elapsed_seconds:.4f}s\n"
            f"Độ đa dạng (Diversity): {div_text}"
        )

        if step.route is not None:
            closed = (*step.route, step.route[0])
            self.tour_var.set(
                f"Tour thế hệ {stat.iteration}: " + " → ".join(str(c + 1) for c in closed)
            )
        else:
            self.tour_var.set(f"Tour thế hệ {stat.iteration}: chưa có dữ liệu lộ trình.")

        title = (
            f"Thế hệ {stat.iteration}/{total_iters}  •  "
            f"{self.result.algorithm.upper()}  •  Best: {stat.best_so_far:g}"
        )
        draw_route_step(
            self.figure,
            self.problem,
            step.route,
            title=title,
            prev_route=step.prev_route,
        )
        self.canvas.draw_idle()

        self._syncing_widgets = True
        try:
            self.scale_var.set(float(index))
            iid = str(index)
            if self.tree.exists(iid):
                self.tree.selection_set(iid)
                self.tree.focus(iid)
                self.tree.see(iid)
        finally:
            self._syncing_widgets = False

    def first_step(self) -> None:
        self.stop_playback()
        self.show_step(0)

    def prev_step(self) -> None:
        self.stop_playback()
        self.show_step(self.current_index - 1)

    def next_step(self) -> None:
        self.stop_playback()
        self.show_step(self.current_index + 1)

    def last_step(self) -> None:
        self.stop_playback()
        self.show_step(len(self.steps) - 1)

    def toggle_play(self) -> None:
        if not self.steps:
            return
        if self.playing:
            self.stop_playback()
            return
        if self.current_index >= len(self.steps) - 1:
            self.show_step(0)
        self.playing = True
        self.btn_play.configure(text="⏸ Dừng")
        self._schedule_next_frame()

    def _schedule_next_frame(self) -> None:
        if not self.playing:
            return
        self._play_after_id = self.after(self._speed_ms(), self._advance_frame)

    def _advance_frame(self) -> None:
        self._play_after_id = None
        if not self.playing:
            return
        if self.current_index >= len(self.steps) - 1:
            self.stop_playback()
            return
        self.show_step(self.current_index + 1)
        if self.current_index >= len(self.steps) - 1:
            self.stop_playback()
        else:
            self._schedule_next_frame()

    def stop_playback(self) -> None:
        self.playing = False
        if self._play_after_id is not None:
            try:
                self.after_cancel(self._play_after_id)
            except tk.TclError:
                pass
            self._play_after_id = None
        self.btn_play.configure(text="▶ Phát")

    def cleanup(self) -> None:
        """Dọn dẹp timer và draw_idle trước khi đóng cửa sổ."""
        self.stop_playback()
        idle = getattr(self.canvas, "_idle_draw_id", None)
        if idle:
            self.canvas.get_tk_widget().after_cancel(idle)
            self.canvas._idle_draw_id = None
