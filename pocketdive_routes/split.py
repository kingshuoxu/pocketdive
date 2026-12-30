"""Route unresolved mappings to a second loopback text model, on one shared budget."""
from dataclasses import dataclass
from autonomous import SafeStop, endpoint
from selective import MENU, INTENT
from . import TrustedEntryPlanner


@dataclass(frozen=True)
class ParserEndpoint:
    base: str
    model: str

    def __post_init__(self):
        if type(self.base) is not str or type(self.model) is not str or not self.model.strip():
            raise ValueError("local parser address and model required")
        endpoint(self.base)


class SplitRouting:
    """Single request at a time, as for the parent LocalPlanner."""
    parser_endpoint = None

    def prepare(self, *args, **kwargs):
        self.provider_trace = []
        return super().prepare(*args, **kwargs)

    def _call(self, policy, state, frame=None, output=96, *, choices=None):
        if (self.provider != "local" or self.key or self.selection_policy != "advisory"
                or type(self.parser_endpoint) is not ParserEndpoint or not self.actions.queries
                or frame is not None or not choices or self.calls >= self.max_calls):
            raise SafeStop("unsupported split call")
        gate = self.actions.queries[-1]["gate"]
        if gate not in (INTENT, MENU) or len(self.actions.queries) != len(self.provider_trace)+1:
            raise SafeStop("unregistered split query")
        original = self.url, self.model
        if gate == INTENT:
            self.url = endpoint(self.parser_endpoint.base)
            self.model = self.parser_endpoint.model
        try:
            self.provider_trace.append({"gate": gate, "model": self.model})
            return super()._call(policy, state, None, output, choices=choices)
        finally:
            self.url, self.model = original


class SplitPlanner(SplitRouting, TrustedEntryPlanner):
    """Supply reviewed peer metadata separately. Without it all normal menu gates apply."""
    def __init__(self, *args, parser_endpoint, **kwargs):
        if type(parser_endpoint) is not ParserEndpoint:
            raise ValueError("use a ParserEndpoint")
        self.parser_endpoint = parser_endpoint
        super().__init__(*args, **kwargs)
