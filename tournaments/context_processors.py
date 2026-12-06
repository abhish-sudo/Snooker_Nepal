from .forms import RegistrationForm
from .models import Tournament

# Pages where a popup would get in the way (checkout/payment, login, admin).
NO_POPUP_NAMESPACES = {'admin', 'orders', 'accounts'}


def registration_popup(request):
    """Supply the tournament (if any) whose registration popup should show.

    A tournament shows the popup when the admin ticked "Show registration popup"
    AND its registration is still open, so the popup turns itself off after the
    deadline or once the tournament is full.
    """
    match = getattr(request, 'resolver_match', None)
    if (match is None or match.namespace in NO_POPUP_NAMESPACES
            or request.path.startswith(('/admin/', '/accounts/', '/orders/'))):
        return {}
    on_tournament_page = match.namespace == 'tournaments' and match.url_name in ('detail', 'success')

    candidates = (
        Tournament.objects
        .filter(show_popup=True, is_approved=True, status='upcoming')
        .order_by('registration_deadline')
    )
    for t in candidates:
        if t.is_registration_open():
            # The form is already on the tournament's own page / just submitted.
            if on_tournament_page and match.kwargs.get('pk') == t.pk:
                return {}
            return {'popup_tournament': t, 'popup_form': RegistrationForm(auto_id='pop_%s')}
    return {}
