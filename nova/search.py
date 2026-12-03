"""Small bounded search algorithms for the executable configuration registry."""
import math


class TreeSearch:
    """UCT over prefixes of discrete configuration choices, without repeat trials."""
    def __init__(self, configs):
        self.paths = {i: (c["context_bytes"], c["preferred"], c["mode"]) for i, c in enumerate(configs)}
        self.remaining = set(self.paths)
        self.stats = {}

    def choose(self):
        if not self.remaining:
            raise ValueError("search exhausted")
        prefix = ()
        pool = set(self.remaining)
        for depth in range(3):
            options = {self.paths[i][depth] for i in pool}
            parent_n = self.stats.get(prefix, (0, 0.0))[0]
            def score(v):
                n, total = self.stats.get(prefix + (v,), (0, 0.0))
                return float("inf") if not n else total/n + math.sqrt(2*math.log(max(2, parent_n))/n)
            best = max(sorted(options), key=score)
            prefix += (best,)
            pool = {i for i in pool if self.paths[i][:len(prefix)] == prefix}
        return min(pool)

    def observe(self, index, reward):
        self.remaining.remove(index)
        path = self.paths[index]
        for depth in range(4):
            prefix = path[:depth]
            n, total = self.stats.get(prefix, (0, 0.0))
            self.stats[prefix] = (n+1, total+reward)


def solve(matrix, vector):
    """Solve a small regularized linear system using pivoted elimination."""
    n = len(vector)
    a = [list(row) + [v] for row, v in zip(matrix, vector)]
    for k in range(n):
        pivot = max(range(k, n), key=lambda i: abs(a[i][k]))
        a[k], a[pivot] = a[pivot], a[k]
        scale = a[k][k]
        if abs(scale) < 1e-12:
            raise ValueError("singular bandit matrix")
        a[k] = [v/scale for v in a[k]]
        for i in range(n):
            if i != k:
                scale = a[i][k]
                a[i] = [v-scale*w for v,w in zip(a[i],a[k])]
    return [row[-1] for row in a]


def dot(a, b):
    return sum(x*y for x,y in zip(a,b))


class LinearUCB:
    """Shared linear reward model with configuration and suite-context features."""
    def __init__(self, configs, sensitive_fraction=0.0, alpha=0.5):
        self.x = []
        for c in configs:
            budget = c["context_bytes"]/48000
            codex = float(c["preferred"] == "codex")
            deep = float(c["mode"] == "deep")
            self.x.append([1.0, budget, codex, deep, sensitive_fraction*deep,
                           sensitive_fraction*budget])
        n = len(self.x[0])
        self.a = [[float(i == j) for j in range(n)] for i in range(n)]
        self.b = [0.0]*n
        self.alpha = alpha
        self.remaining = set(range(len(configs)))

    def choose(self):
        if not self.remaining:
            raise ValueError("search exhausted")
        theta = solve(self.a, self.b)
        def score(i):
            x = self.x[i]
            return dot(theta, x) + self.alpha*math.sqrt(max(0, dot(x, solve(self.a, x))))
        return max(sorted(self.remaining), key=score)

    def observe(self, index, reward):
        self.remaining.remove(index)
        x = self.x[index]
        for i in range(len(x)):
            self.b[i] += reward*x[i]
            for j in range(len(x)):
                self.a[i][j] += x[i]*x[j]
