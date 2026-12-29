import os

from django import forms
from django.db import transaction
from django.db.models import Q
from PIL import Image

from accounts.forms import BootstrapMixin, RegistrationForm, clean_bd_phone
from accounts.models import User
from marketplace.models import ProviderDocument, ProviderProfile, ProviderService, ServiceCategory

MAX_IMAGE_MB = 2
MAX_DOCUMENT_MB = 5


def check_size(upload, max_mb):
    if upload.size > max_mb * 1024 * 1024:
        raise forms.ValidationError(f"The file must be smaller than {max_mb} MB.")


class ProviderRegistrationForm(RegistrationForm):
    """Same account fields and checks as the customer form, plus the provider details."""

    location = forms.CharField(label="Neighborhood / Service area", max_length=120,
                               widget=forms.TextInput(attrs={"placeholder": "e.g. Mirpur 10, Dhaka"}))
    category = forms.ModelChoiceField(label="Service category", queryset=ServiceCategory.objects.all(),
                                      empty_label="Choose your main service")
    skills = forms.CharField(label="Short description about your experience", max_length=1000,
                             widget=forms.Textarea(attrs={"rows": 3, "placeholder": "e.g. 6 years of house wiring and fan installation"}))

    class Meta(RegistrationForm.Meta):
        labels = {"address": "Address"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["address"].required = True

    @transaction.atomic
    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = User.ROLE_PROVIDER
        user.save()
        profile = ProviderProfile.objects.create(
            user=user, display_name=user.full_name, phone=user.phone,
            location=self.cleaned_data["location"], service_area=self.cleaned_data["location"],
            skills=self.cleaned_data["skills"], status=ProviderProfile.PENDING)
        profile.categories.add(self.cleaned_data["category"])
        return user


class ProviderProfileForm(BootstrapMixin, forms.ModelForm):
    # These three belong to the User account, so they are saved there too
    full_name = forms.CharField(max_length=120)
    phone = forms.CharField(label="Phone number", max_length=20)
    address = forms.CharField(max_length=255)

    class Meta:
        model = ProviderProfile
        fields = ["photo", "headline", "location", "service_area", "experience_years", "description", "skills",
                  "latitude", "longitude"]
        labels = {"photo": "Profile picture", "location": "Neighborhood", "experience_years": "Years of experience"}
        widgets = {
            "photo": forms.FileInput(attrs={"accept": "image/*"}),
            "headline": forms.TextInput(attrs={"placeholder": "e.g. Licensed electrician for homes and shops"}),
            "service_area": forms.TextInput(attrs={"placeholder": "e.g. Mirpur 10, Mirpur 11 and Kazipara"}),
            "description": forms.Textarea(attrs={"rows": 3, "placeholder": "Introduce yourself to customers"}),
            "skills": forms.Textarea(attrs={"rows": 4, "placeholder": "Your skills, training and past work"}),
            "latitude": forms.HiddenInput(), "longitude": forms.HiddenInput(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        user = self.instance.user
        self.initial.update(full_name=user.full_name, phone=user.phone, address=user.address)
        self.fields["service_area"].required = True

    def clean_full_name(self):
        name = self.cleaned_data["full_name"].strip()
        if len(name) < 3:
            raise forms.ValidationError("Please enter your full name.")
        return name

    def clean_phone(self):
        return clean_bd_phone(self.cleaned_data["phone"])

    def clean_photo(self):
        photo = self.cleaned_data.get("photo")
        if "photo" in self.files and photo:
            check_size(photo, MAX_IMAGE_MB)
        return photo

    @transaction.atomic
    def save(self, commit=True):
        profile = super().save(commit=False)
        user = profile.user
        user.full_name = profile.display_name = self.cleaned_data["full_name"]
        user.phone = profile.phone = self.cleaned_data["phone"]
        user.address = self.cleaned_data["address"]
        user.save()
        profile.save()
        return profile


class ServiceForm(BootstrapMixin, forms.ModelForm):
    NEGOTIABLE = "negotiable"
    FIXED = "fixed"
    price_type = forms.ChoiceField(label="Price type", initial=NEGOTIABLE, widget=forms.RadioSelect,
                                   choices=[(NEGOTIABLE, "Negotiable"), (FIXED, "Fixed price")])

    class Meta:
        model = ProviderService
        fields = ["title", "category", "description", "image", "price", "price_unit"]
        labels = {"title": "Service name", "description": "Short description", "image": "Service image (optional)",
                  "price": "Listed price (৳)", "price_unit": "Price is charged"}
        widgets = {
            "title": forms.TextInput(attrs={"placeholder": "e.g. Fan installation"}),
            "description": forms.Textarea(attrs={"rows": 2, "maxlength": 255, "placeholder": "What is included in this service?"}),
            "image": forms.FileInput(attrs={"accept": "image/*"}),
            "price": forms.NumberInput(attrs={"min": 0, "step": 1}),
            "price_unit": forms.TextInput(attrs={"list": "price-units", "placeholder": "per visit"}),
        }

    def __init__(self, *args, provider, **kwargs):
        super().__init__(*args, **kwargs)
        self.provider = provider
        self.fields["description"].required = True
        # Emergency categories (nurse, ambulance...) need administrator approval, so a provider
        # can only pick the emergency categories already on the profile.
        self.fields["category"].queryset = ServiceCategory.objects.filter(
            Q(is_emergency=False) | Q(providers=provider)).distinct()
        self.fields["category"].empty_label = "Choose a category"
        if self.instance.pk:
            self.initial["price_type"] = self.NEGOTIABLE if self.instance.is_negotiable else self.FIXED
        elif provider.primary_category:
            self.initial.setdefault("category", provider.primary_category.pk)

    def clean_price(self):
        price = self.cleaned_data["price"]
        if price < 0:
            raise forms.ValidationError("Price cannot be negative.")
        return price

    def clean_image(self):
        image = self.cleaned_data.get("image")
        if "image" in self.files and image:
            check_size(image, MAX_IMAGE_MB)
        return image

    def clean(self):
        cleaned = super().clean()
        category, price = cleaned.get("category"), cleaned.get("price")
        # Only voluntary emergency help (e.g. blood donation) may be free
        if price == 0 and category and not category.is_emergency:
            self.add_error("price", "Price must be greater than zero.")
        return cleaned

    @transaction.atomic
    def save(self, commit=True):
        service = super().save(commit=False)
        service.provider = self.provider
        service.is_negotiable = self.cleaned_data["price_type"] == self.NEGOTIABLE
        service.save()
        self.provider.sync_categories()
        return service


class DocumentForm(BootstrapMixin, forms.ModelForm):
    ALLOWED = [".pdf", ".jpg", ".jpeg", ".png"]

    class Meta:
        model = ProviderDocument
        fields = ["document_type", "title", "file"]
        labels = {"title": "Title (optional)"}
        help_texts = {"file": "PDF, JPG or PNG, up to 5 MB. Only you and the NEH admin can open it."}
        widgets = {"title": forms.TextInput(attrs={"placeholder": "e.g. NID front side"}),
                   "file": forms.FileInput(attrs={"accept": ".pdf,.jpg,.jpeg,.png"})}

    def clean_file(self):
        upload = self.cleaned_data["file"]
        check_size(upload, MAX_DOCUMENT_MB)
        extension = os.path.splitext(upload.name)[1].lower()
        if extension not in self.ALLOWED:
            raise forms.ValidationError("Only PDF, JPG and PNG files are allowed.")
        # Look inside the file too: the name alone can be faked
        upload.seek(0)
        if extension == ".pdf":
            valid = upload.read(5) == b"%PDF-"
        else:
            try:
                image = Image.open(upload)
                image.verify()
                valid = image.format in ("JPEG", "PNG")
            except Exception:
                valid = False
        upload.seek(0)
        if not valid:
            raise forms.ValidationError("This file looks damaged. Please upload a clear PDF, JPG or PNG.")
        return upload
