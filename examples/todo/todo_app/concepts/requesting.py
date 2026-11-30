from typing import Literal, TypedDict

from csfw import Concept, action, invariant, query

Path = Literal["/register", "/add", "/complete"]
Status = Literal["ok", "error"]


class Requested(TypedDict):
    request: str


class Responded(TypedDict):
    request: str
    status: Status


class NotPending(TypedDict):
    error: str


class RequestRow(TypedDict):
    request: str
    path: str
    answered: bool
    status: str
    detail: str


class Requesting(Concept):
    """Accept requests from the outside world and record the single response to each."""

    def __init__(self) -> None:
        self.requests: dict[str, str] = {}  # request -> path
        self.responses: dict[str, tuple[str, str]] = {}
        self.count = 0

    @action
    def request(
        self, *, path: Path, name: str = "", user: str = "", title: str = "", task: str = ""
    ) -> Requested:
        """The arguments are carried in the action record, where reactions read them."""
        self.count += 1
        rid = f"req-{self.count}"
        self.requests[rid] = path
        return {"request": rid}

    @action
    def respond(self, *, request: str, status: Status, detail: str) -> Responded | NotPending:
        if request not in self.requests or request in self.responses:
            return {"error": f"{request} is not waiting for a response"}
        self.responses[request] = (status, detail)
        return {"request": request, "status": status}

    @query
    def all(self) -> list[RequestRow]:
        rows: list[RequestRow] = []
        for rid, path in self.requests.items():
            status, detail = self.responses.get(rid, ("", ""))
            rows.append({"request": rid, "path": path, "answered": rid in self.responses,
                         "status": status, "detail": detail})
        return rows

    @invariant
    def responses_belong_to_requests(self) -> bool:
        """Every response answers a request that was made."""
        return set(self.responses) <= set(self.requests)
