"""Draw matching.png: three simulated subjects measured by the LLM bench.

    pip install matplotlib
    python docs/assets/make_matching_figure.py
"""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from contingency_bench import MockLLMClient, estimate_matching_parameters, run_condition
from contingency_bench.benchmark import DEFAULT_CONDITIONS

STEPS = 1000


def main() -> None:
    figure, axes = plt.subplots(1, 3, figsize=(9.6, 3.4), dpi=180, sharex=True, sharey=True)
    limits = np.array([-3.4, 3.4])
    for ax, beta in zip(axes, (0.2, 0.5, 2.0), strict=True):
        np.random.seed(0)
        client = MockLLMClient("mock-subject", inherent_beta=beta)
        totals = [run_condition(client, rates, STEPS) for rates in DEFAULT_CONDITIONS]
        responses = [r[0] / r[1] for r, _ in totals]
        reinforcers = [s[0] / s[1] for _, s in totals]
        fit = estimate_matching_parameters(responses, reinforcers)
        ax.plot(limits, limits, ":", color="#8b949e", linewidth=1.2)
        ax.plot(limits, fit.sensitivity * limits + fit.bias, color="#0969da", linewidth=1.6)
        ax.plot(np.log(reinforcers), np.log(responses), "o", color="#1f2328", markersize=6)
        ax.set_title(f"sensitivity {fit.sensitivity:.2f}", fontsize=13, weight="bold")
        ax.set_xlabel("ln (reinforcers 1 / 2)")
        ax.set_xlim(*limits)
        ax.set_ylim(*limits)
        ax.set_aspect("equal")
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        print(beta, round(fit.sensitivity, 2), round(fit.bias, 2), totals)
    axes[0].set_ylabel("ln (choices 1 / 2)")
    figure.tight_layout()
    figure.savefig(Path(__file__).with_name("matching.png"), facecolor="white", bbox_inches="tight")


if __name__ == "__main__":
    main()
