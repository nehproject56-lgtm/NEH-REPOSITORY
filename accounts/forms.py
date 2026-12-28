import re

from django import forms
from django.contrib.auth import password_validation
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm, PasswordResetForm, SetPasswordForm

from .models import User

class BootstrapMixin:
    """Adds Bootstrap 5 CSS classes to every field widget (keeps templates simple)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            w = field.widget
            if isinstance(w, (forms.CheckboxInput,)):
                css = "form-check-input"
            elif isinstance(w, (forms.RadioSelect, forms.HiddenInput)):
                continue
            elif isinstance(w, forms.Select):
                css = "form-select"
            else:
                css = "form-control"
            w.attrs["class"] = (css + " " + w.attrs.get("class", "")).strip()


BD_PHONE = re.compile(r"^(\+?880)?0?1[3-9]\d{8}$")


def clean_bd_phone(value):
    phone = value.replace(" ", "").replace("-", "")
    if not BD_PHONE.match(phone):
        raise forms.ValidationError("Enter a valid Bangladeshi mobile number, e.g. 01712345678.")
    return phone


class RegistrationForm(BootstrapMixin, forms.ModelForm):
    password1 = forms.CharField(label="Password", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
                                help_text="At least 8 characters, not too common and not only numbers.")
    password2 = forms.CharField(label="Confirm password", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    class Meta:
        model = User
        fields = ["full_name", "email", "phone", "address"]
        labels = {"address": "Address / Neighborhood"}
        widgets = {
            "full_name": forms.TextInput(attrs={"placeholder": "e.g. Nusrat Jahan", "autocomplete": "name"}),
            "email": forms.EmailInput(attrs={"placeholder": "you@example.com", "autocomplete": "email"}),
            "phone": forms.TextInput(attrs={"placeholder": "01XXXXXXXXX", "autocomplete": "tel"}),
            "address": forms.TextInput(attrs={"placeholder": "House, road, area (e.g. Mirpur 10, Dhaka)"}),
        }

    def clean_email(self):
        email = self.cleaned_data["email"].lower().strip()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email

    def clean_phone(self):
        return clean_bd_phone(self.cleaned_data["phone"])

    def clean_full_name(self):
        name = self.cleaned_data["full_name"].strip()
        if len(name) < 3:
            raise forms.ValidationError("Please enter your full name.")
        return name

    def clean(self):
        cleaned = super().clean()
        p1, p2 = cleaned.get("password1"), cleaned.get("password2")
        if p1 and p2 and p1 != p2:
            self.add_error("password2", "The two passwords do not match.")
        if p1:
            temp_user = User(email=cleaned.get("email", ""), full_name=cleaned.get("full_name", ""))
            try:
                password_validation.validate_password(p1, temp_user)
            except forms.ValidationError as e:
                self.add_error("password1", e)
        if not cleaned.get("address"):
            self.add_error("address", "Please enter your address or neighborhood.")
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = User.ROLE_CUSTOMER
        user.set_password(self.cleaned_data["password1"])  # hashed with PBKDF2
        if commit:
            user.save()
        return user


class EmailLoginForm(BootstrapMixin, AuthenticationForm):
    username = forms.EmailField(label="Email address", widget=forms.EmailInput(attrs={"autofocus": True, "placeholder": "you@example.com"}))
    remember_me = forms.BooleanField(required=False, initial=True, label="Keep me signed in")

    error_messages = {
        "invalid_login": "Incorrect email or password. Please try again.",
        "inactive": "This account is inactive.",
    }


class OTPForm(BootstrapMixin, forms.Form):
    code = forms.CharField(label="6-digit code", max_length=6, min_length=6,
                           widget=forms.TextInput(attrs={"inputmode": "numeric", "autocomplete": "one-time-code",
                                                         "placeholder": "••••••", "class": "text-center fs-4 otp-input"}))

    def clean_code(self):
        code = self.cleaned_data["code"].strip()
        if not code.isdigit():
            raise forms.ValidationError("The code contains only numbers.")
        return code


class ProfileForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = User
        fields = ["full_name", "phone", "address", "latitude", "longitude", "profile_picture"]
        labels = {"address": "Address / Neighborhood"}
        widgets = {"latitude": forms.HiddenInput(), "longitude": forms.HiddenInput(),
                   "profile_picture": forms.FileInput(attrs={"accept": "image/*"})}

    def clean_phone(self):
        return clean_bd_phone(self.cleaned_data["phone"])

    def clean_profile_picture(self):
        pic = self.cleaned_data.get("profile_picture")
        if pic and hasattr(pic, "size") and pic.size > 2 * 1024 * 1024:
            raise forms.ValidationError("Image must be smaller than 2 MB.")
        return pic


class NEHPasswordChangeForm(BootstrapMixin, PasswordChangeForm):
    pass


class NEHPasswordResetForm(BootstrapMixin, PasswordResetForm):
    pass


class NEHSetPasswordForm(BootstrapMixin, SetPasswordForm):
    pass
