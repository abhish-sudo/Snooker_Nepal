import urllib.parse
from django.shortcuts import render, get_object_or_404, redirect
from django.core.mail import send_mail
from django.conf import settings
from django.contrib import messages
from .models import Tournament, Registration
from .forms import RegistrationForm
from django.contrib.auth.decorators import login_required
from django.utils import timezone


def tournament_list(request):
    """Main calendar page — lists upcoming, ongoing, completed tournaments."""
    base_qs = Tournament.objects.filter(is_approved=True)

    # Filter by city if provided
    city_filter = request.GET.get('city', '').strip()
    if city_filter:
        base_qs = base_qs.filter(city__icontains=city_filter)

    upcoming  = base_qs.filter(status='upcoming').order_by('start_date')
    ongoing   = base_qs.filter(status='ongoing').order_by('start_date')
    completed = base_qs.filter(status='completed').order_by('-end_date')[:10]

    # Distinct city list for filter dropdown
    all_cities = (
        Tournament.objects
        .filter(is_approved=True)
        .values_list('city', flat=True)
        .distinct()
        .order_by('city')
    )

    return render(request, 'tournaments/list.html', {
        'upcoming':    upcoming,
        'ongoing':     ongoing,
        'completed':   completed,
        'all_cities':  all_cities,
        'city_filter': city_filter,
    })


def tournament_detail(request, pk):
    """Detail page with registration form.

    The site-wide registration popup also posts here, so on a validation
    error the player lands on this page with their answers and errors shown.
    """
    tournament = get_object_or_404(Tournament, pk=pk, is_approved=True)
    form = RegistrationForm()

    if request.method == 'POST':
        if not tournament.is_registration_open():
            messages.error(request, 'Registration for this tournament is closed.')
            return redirect('tournaments:detail', pk=pk)

        form = RegistrationForm(request.POST, request.FILES)
        if form.is_valid():
            phone = form.cleaned_data['phone']
            if Registration.objects.filter(tournament=tournament, phone=phone).exists():
                form.add_error(
                    'phone',
                    'This number is already registered for this tournament. '
                    'Contact the organiser if you need to change anything.'
                )
            else:
                reg = form.save(commit=False)
                reg.tournament = tournament
                reg.save()
                _notify_admin(reg)
                request.session['last_registration_id'] = reg.pk
                return redirect('tournaments:success', pk=tournament.pk)

    return render(request, 'tournaments/detail.html', {
        'tournament': tournament,
        'form':       form,
        'reg_open':   tournament.is_registration_open(),
    })


def registration_success(request, pk):
    """Shown after a successful registration (safe to refresh)."""
    reg = (
        Registration.objects
        .select_related('tournament')
        .filter(pk=request.session.get('last_registration_id'), tournament_id=pk)
        .first()
    )
    if not reg:
        return redirect('tournaments:detail', pk=pk)

    tournament = reg.tournament
    wa_text = (
        f"Hello! I just registered for *{tournament.name}*.\n"
        f"Name: {reg.full_name}\n"
        f"Club: {reg.club_or_hall}\n"
        f"Hometown: {reg.city}\n"
        f"WhatsApp: {reg.phone}"
    )
    wa_url = (
        f"https://wa.me/977{tournament.contact_phone}"
        f"?text={urllib.parse.quote(wa_text)}"
    )
    return render(request, 'tournaments/success.html', {
        'tournament':   tournament,
        'registration': reg,
        'whatsapp_url': wa_url,
    })


def _notify_admin(reg):
    """Email the admin about a new registration. Never blocks registration."""
    tournament = reg.tournament
    try:
        send_mail(
            subject=f'New Registration — {tournament.name}',
            message=(
                f'Name: {reg.full_name}\n'
                f'WhatsApp: {reg.phone}\n'
                f'Club: {reg.club_or_hall}\n'
                f'Hometown: {reg.city}\n'
                f'Age: {reg.age}\n'
                f'Photo: {"Yes" if reg.photo else "No"}\n'
                f'Tournament: {tournament.name}\n'
                f'Date: {tournament.start_date}\n'
            ),
            from_email=getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@snookernepal.com'),
            recipient_list=[settings.TOURNAMENT_NOTIFY_EMAIL],
            fail_silently=True,
        )
    except Exception:
        pass


@login_required
def submit_tournament(request):
    from .forms import TournamentSubmitForm
    
    if request.method == 'POST':
        form = TournamentSubmitForm(request.POST, request.FILES)
        if form.is_valid():
            tournament = form.save(commit=False)
            tournament.is_approved = False
            tournament.save()
            messages.success(request, 'Tournament submitted! It will appear after review.')
            return redirect('tournaments:list')
        else:
            print('FORM ERRORS:', form.errors)  # ← add this line
    else:
        form = TournamentSubmitForm()
    
    return render(request, 'tournaments/submit.html', {'form': form})