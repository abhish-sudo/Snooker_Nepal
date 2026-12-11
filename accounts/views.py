from django.shortcuts import render, redirect
from django.contrib.auth import login, logout, authenticate
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.exceptions import ValidationError
from .forms import UserRegistrationForm, UserLoginForm, UserUpdateForm, ProfileUpdateForm


def register(request):
    """User registration"""
    if request.user.is_authenticated:
        return redirect('products:home')
    
    if request.method == 'POST':
        form = UserRegistrationForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user, backend='django.contrib.auth.backends.ModelBackend')
            messages.success(request, 'Account created successfully!')
            return redirect('products:home')
        else:
            messages.error(request, 'Please correct the errors below.')
    else:
        form = UserRegistrationForm()
    
    return render(request, 'accounts/register.html', {'form': form})


def user_login(request):
    """User login"""
    if request.user.is_authenticated:
        return redirect('products:home')
    
    if request.method == 'POST':
        form = UserLoginForm(request, data=request.POST)
        if form.is_valid():
            username = form.cleaned_data.get('username')
            password = form.cleaned_data.get('password')
            user = authenticate(username=username, password=password)
            if user is not None:
                login(request, user)
                messages.success(request, f'Welcome back, {user.first_name or user.username}!')
                
                # Redirect to next page or home
                next_page = request.GET.get('next', 'products:home')
                return redirect(next_page)
        else:
            messages.error(request, 'Invalid username or password.')
    else:
        form = UserLoginForm()
    
    return render(request, 'accounts/login.html', {'form': form})


def user_logout(request):
    """User logout"""
    logout(request)
    messages.success(request, 'You have been logged out.')
    return redirect('products:home')


@login_required
def profile(request):
    from .models import UserProfile
    from orders.models import Order
    profile, _ = UserProfile.objects.get_or_create(user=request.user)

    if request.method == 'POST':
        user = request.user
        user.first_name = request.POST.get('first_name', user.first_name)
        user.last_name  = request.POST.get('last_name', user.last_name)
        user.email      = request.POST.get('email', user.email)
        user.save()
        if request.FILES.get('avatar'):
            # Same checks as every visitor upload: size, real image content, then compressed
            # and stripped of metadata before it is stored privately.
            avatar_field = UserProfile._meta.get_field('avatar').formfield()
            try:
                profile.avatar = avatar_field.clean(request.FILES['avatar'])
            except ValidationError as e:
                messages.error(request, ' '.join(e.messages))
                return redirect('accounts:profile')
            profile.save()
        messages.success(request, 'Profile updated successfully.')
        return redirect('accounts:profile')

    orders = request.user.orders.prefetch_related('items').order_by('-created_at')
    return render(request, 'orders/order_list.html', {'orders': orders})