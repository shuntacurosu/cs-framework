from todo_requirements import INVARIANTS

from csfw import App

from .concepts.notifying import Notifying
from .concepts.registering import Registering
from .concepts.requesting import Requesting
from .concepts.tasking import Tasking
from .reactions import REACTIONS


def build_app() -> App:
    return App(
        concepts=[Requesting(), Registering(), Tasking(), Notifying()],
        reactions=REACTIONS,
        entry=[Requesting.request],
        invariants=INVARIANTS,
    )
