"""5.14 reads formally recorded outputs without changing the 5.13 format."""
from .profile5_14 import settings_dir
from .service5_13 import Workstation513


class Workstation514(Workstation513):
    def __init__(self, state_dir=None):
        super().__init__(state_dir=state_dir or settings_dir())

    def review_saved_svg(self, target, *, cancelled=None):
        from .publication_svg_match514 import review_saved_svg

        return review_saved_svg(self, target, cancelled=cancelled)

    def figure_publication_impact(self, impact, *, event_id=None):
        from .publication_trace514 import figure_publication_impact

        return figure_publication_impact(self, impact, event_id=event_id)
