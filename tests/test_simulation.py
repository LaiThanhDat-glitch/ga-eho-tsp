"""Kiểm thử lịch sử lộ trình tốt nhất và xây dựng các bước mô phỏng thế hệ."""

from pathlib import Path

import pytest

from ga_eho_tsp.algorithms.eho import solve as eho_solve
from ga_eho_tsp.algorithms.ga import solve as ga_solve
from ga_eho_tsp.data.matrix_loader import load_matrix
from ga_eho_tsp.domain.models import EHOConfig, GAConfig

DATA_DIR = Path(__file__).resolve().parents[1] / "data"


def test_ga_records_best_route_history_and_builds_simulation_steps():
    from ga_eho_tsp.gui.simulation import build_simulation_steps

    problem = load_matrix(DATA_DIR / "15Cities-1194.txt")
    result = ga_solve(problem, GAConfig(generations=20, max_iterations=20, seed=42))

    milestones = result.metadata.get("best_route_history")
    assert isinstance(milestones, list) and len(milestones) >= 1
    assert milestones[0]["iteration"] == 0
    assert tuple(milestones[-1]["route"]) == result.best_route
    assert milestones[-1]["distance"] == pytest.approx(result.best_distance)

    all_steps = build_simulation_steps(result, only_improvements=False)
    assert len(all_steps) == len(result.history)
    assert all_steps[0].stat.iteration == 0
    assert all_steps[-1].route == result.best_route
    assert all(step.route is not None for step in all_steps)

    improved_steps = build_simulation_steps(result, only_improvements=True)
    assert len(improved_steps) <= len(all_steps)
    assert improved_steps[0].stat.iteration == 0
    assert improved_steps[-1].stat.iteration == result.history[-1].iteration


@pytest.mark.parametrize("variant", ["random_key", "discrete"])
def test_eho_records_best_route_history_and_builds_simulation_steps(variant: str):
    from ga_eho_tsp.gui.simulation import build_simulation_steps

    problem = load_matrix(DATA_DIR / "15Cities-1194.txt")
    result = eho_solve(
        problem,
        EHOConfig(
            clan_count=2,
            elephants_per_clan=6,
            iterations=15,
            max_iterations=15,
            variant=variant,
            seed=42,
        ),
    )

    milestones = result.metadata.get("best_route_history")
    assert isinstance(milestones, list) and len(milestones) >= 1
    assert milestones[0]["iteration"] == 0
    assert tuple(milestones[-1]["route"]) == result.best_route

    all_steps = build_simulation_steps(result, only_improvements=False)
    assert len(all_steps) == len(result.history)
    assert all_steps[-1].route == result.best_route
