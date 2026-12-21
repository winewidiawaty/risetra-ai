from app.agents.citation_auditor import CitationAuditor
from app.agents.deep_reader import DeepReader
from app.agents.literature_scout import LiteratureScout
from app.agents.synthesis import GapFinder, ReviewWriter


def register(registry, settings):
    for agent in (
        LiteratureScout(settings),
        CitationAuditor(),
        DeepReader(settings),
        ReviewWriter(settings),
        GapFinder(settings),
    ):
        registry.register(agent)
