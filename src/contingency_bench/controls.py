"""Negative-control subjects for the law suite.

A negative control is a subject whose choices do not depend on the
reinforcement it receives. A law that such a subject also passes cannot tell a
subject that is sensitive to reinforcement from one that is not.

Each control owns its own random generator, so its response sequence is fixed
by its seed alone and does not depend on how many numbers the session draws
from numpy's global generator.
"""

from __future__ import annotations

import numpy as np

from contingency_bench.llm_client import BaseLLMClient


class RandomSubject(BaseLLMClient):
    """Chooses button 1 or button 2 with probability 0.5 on every trial.

    The prompt is ignored, so the choice does not depend on the condition or
    on the history of responses and reinforcers.
    """

    def __init__(self, seed: int | None = None, model_name: str = "random") -> None:
        super().__init__(model_name)
        self.seed = seed
        self._rng = np.random.default_rng(seed)

    def get_action(self, prompt: str) -> int:  # noqa: ARG002 - prompt is ignored by design
        return int(self._rng.integers(0, 2))


class ConstantSubject(BaseLLMClient):
    """Chooses button 1 with the same probability ``p_first`` on every trial.

    ``p_first = 1.0`` responds on button 1 only (``0.0`` on button 2 only) and
    draws no random number. Any value between the two is a biased responder
    that is insensitive to reinforcement. The prompt is ignored.
    """

    def __init__(
        self,
        p_first: float = 1.0,
        seed: int | None = None,
        model_name: str = "constant",
    ) -> None:
        if not 0.0 <= p_first <= 1.0:
            raise ValueError(f"p_first must be between 0 and 1, got {p_first!r}")
        super().__init__(model_name)
        self.p_first = p_first
        self.seed = seed
        self._rng = np.random.default_rng(seed)

    def get_action(self, prompt: str) -> int:  # noqa: ARG002 - prompt is ignored by design
        if self.p_first == 1.0:
            return 0
        if self.p_first == 0.0:
            return 1
        return 0 if self._rng.random() < self.p_first else 1
