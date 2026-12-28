from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, update_session_auth_hash
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.core.mail import send_mail
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.views.decorators.http import require_POST

from .forms import EmailLoginForm, NEHPasswordChangeForm as PasswordChangeForm, OTPForm, ProfileForm, RegistrationForm
from .models import EmailOTP


def send_otp_email(user):
    otp = EmailOTP.create_for(user)
    send_mail(
        subject="Your NEH verification code",
        message=(f"Hello {user.first_name_display},\n\nYour Neighborhood Emergency Helper verification code is: {otp.code}\n"
                 f"It expires in {EmailOTP.VALID_MINUTES} minutes.\n\nIf you did not create an account, ignore this email."),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
        fail_silently=True,
    )
    return otp


def register(request):
    if request.user.is_authenticated:
        return redirect(request.user.dashboard_url)
    form = RegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        send_otp_email(user)
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        messages.success(request, "Account created! We sent a 6-digit code to your email to verify it.")
        return redirect("accounts:verify_email")
    return render(request, "accounts/register.html", {"form": form})


class CustomerLoginView(auth_views.LoginView):
    template_name = "accounts/login.html"
    authentication_form = EmailLoginForm
    redirect_authenticated_user = True

    def form_valid(self, form):
        response = super().form_valid(form)
        if not form.cleaned_data.get("remember_me"):
            self.request.session.set_expiry(0)  # session ends when browser closes
        user = form.get_user()
        if settings.EMAIL_OTP_REQUIRED and not user.email_verified:
            send_otp_email(user)
            messages.info(self.request, "Please verify your email address first. We sent you a new code.")
            return redirect("accounts:verify_email")
        messages.success(self.request, f"Welcome back, {user.first_name_display}!")
        return response

    def get_success_url(self):
        user = self.request.user
        if user.is_provider:
            return reverse_lazy("providers:dashboard")
        if user.is_staff and not user.is_customer:
            return "/admin/"
        return super().get_success_url()


@login_required
def verify_email(request):
    user = request.user
    if user.email_verified:
        return redirect(request.user.dashboard_url)
    form = OTPForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        otp = user.otps.filter(code=form.cleaned_data["code"], is_used=False).order_by("-created_at").first()
        if otp and otp.is_valid():
            otp.is_used = True
            otp.save(update_fields=["is_used"])
            user.email_verified = True
            user.save(update_fields=["email_verified"])
            messages.success(request, "Email verified. Your account is ready.")
            return redirect(request.user.dashboard_url)
        form.add_error("code", "This code is wrong or has expired.")
    return render(request, "accounts/verify_email.html", {
        "form": form, "otp_required": settings.EMAIL_OTP_REQUIRED,
        "demo_email": settings.EMAIL_BACKEND.endswith("console.EmailBackend"),
    })


@login_required
@require_POST
def resend_otp(request):
    if not request.user.email_verified:
        send_otp_email(request.user)
        messages.info(request, "A new code has been sent to your email.")
    return redirect("accounts:verify_email")


@login_required
def profile(request):
    user = request.user
    if user.is_provider:
        return redirect("providers:profile")
    form = ProfileForm(request.POST or None, request.FILES or None, instance=user, prefix="p")
    pw_form = PasswordChangeForm(user, request.POST if "change_password" in request.POST else None, prefix="pw")
    if request.method == "POST":
        if "change_password" in request.POST:
            form = ProfileForm(instance=user, prefix="p")
            if pw_form.is_valid():
                pw_form.save()
                update_session_auth_hash(request, pw_form.user)  # stay logged in
                messages.success(request, "Password changed successfully.")
                return redirect("accounts:profile")
        elif form.is_valid():
            form.save()
            messages.success(request, "Profile updated.")
            return redirect("accounts:profile")
    return render(request, "accounts/profile.html", {"form": form, "pw_form": pw_form, "section": "profile"})
