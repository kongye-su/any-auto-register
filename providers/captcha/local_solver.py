"""Local Turnstile solver (Camoufox / patchright)."""
from providers.captcha.base import BaseCaptcha
from providers.registry import register_provider
from . import solver_manager


@register_provider("captcha", "local_solver")
class LocalSolverCaptcha(BaseCaptcha):
    """调用本地 api_solver 服务解 Turnstile（Camoufox/patchright）"""

    def __init__(self, solver_url: str = ""):
        self.solver_url = solver_url.strip().rstrip("/") or solver_manager.SOLVER_URL

    @classmethod
    def from_config(cls, config: dict) -> 'LocalSolverCaptcha':
        return cls(str(config.get("solver_url", "") or ""))

    def ensure_ready(self) -> None:
        if self.solver_url == solver_manager.SOLVER_URL and not solver_manager.start():
            raise RuntimeError("本地 Turnstile Solver 未能启动")

    def solve_turnstile(self, page_url: str, site_key: str) -> str:
        import requests, time
        # 提交任务
        r = requests.get(
            f"{self.solver_url}/turnstile",
            params={"url": page_url, "sitekey": site_key},
            timeout=15,
        )
        r.raise_for_status()
        task_id = r.json().get("taskId")
        if not task_id:
            raise RuntimeError(f"LocalSolver 未返回 taskId: {r.text}")
        # 轮询结果
        for _ in range(60):
            time.sleep(2)
            res = requests.get(
                f"{self.solver_url}/result",
                params={"id": task_id},
                timeout=10,
            )
            if res.status_code == 200:
                data = res.json()
                if data.get("errorId"):
                    message = data.get("errorDescription") or data.get("errorCode") or data
                    raise RuntimeError(f"LocalSolver Turnstile 失败: {message}")
                status = data.get("status")
                if status == "ready":
                    token = data.get("solution", {}).get("token")
                    if token:
                        return token
                elif status == "CAPTCHA_FAIL":
                    raise RuntimeError("LocalSolver Turnstile 失败")
        raise TimeoutError("LocalSolver Turnstile 超时")

    def solve_image(self, image_b64: str) -> str:
        raise NotImplementedError
