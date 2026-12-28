from datetime import date

from django import forms

from accounts.forms import BootstrapMixin, clean_bd_phone
from marketplace.models import ServiceCategory

from .models import Booking, Message, Review


class BookingForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Booking
        fields = ["service", "service_location", "latitude", "longitude", "preferred_date", "preferred_time",
                  "problem_description", "offered_price", "additional_instructions"]
        labels = {"service": "Selected service", "offered_price": "Your offered price (৳)",
                  "problem_description": "Describe the problem"}
        widgets = {
            "preferred_date": forms.DateInput(attrs={"type": "date"}),
            "preferred_time": forms.TimeInput(attrs={"type": "time"}),
            "problem_description": forms.Textarea(attrs={"rows": 3, "placeholder": "e.g. Kitchen sink pipe is leaking since morning"}),
            "additional_instructions": forms.Textarea(attrs={"rows": 2, "placeholder": "e.g. Call before coming, 3rd floor, lift available"}),
            "service_location": forms.TextInput(attrs={"placeholder": "House, road, area"}),
            "latitude": forms.HiddenInput(), "longitude": forms.HiddenInput(),
            "offered_price": forms.NumberInput(attrs={"min": 0, "step": 1}),
        }

    def __init__(self, *args, provider=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.provider = provider
        self.fields["service"].queryset = provider.services.select_related("category")
        self.fields["service"].empty_label = None
        self.fields["service"].label_from_instance = lambda s: f"{s.title} - ৳{s.price:,.0f} {s.price_unit}" + (" (negotiable)" if s.is_negotiable else "")
        for name in ["preferred_date", "preferred_time", "offered_price", "service"]:
            self.fields[name].required = True

    def clean_preferred_date(self):
        d = self.cleaned_data["preferred_date"]
        if d and d < date.today():
            raise forms.ValidationError("Please choose today or a future date.")
        return d

    def clean_offered_price(self):
        price = self.cleaned_data["offered_price"]
        if price is not None and price < 0:
            raise forms.ValidationError("Price cannot be negative.")
        return price

    def clean(self):
        cleaned = super().clean()
        service, price = cleaned.get("service"), cleaned.get("offered_price")
        if service and price == 0 and service.price > 0:
            self.add_error("offered_price", "Price must be greater than zero.")
        elif service and price is not None and not service.is_negotiable and price != service.price:
            self.add_error("offered_price", f"This service has a fixed price of ৳{service.price:,.0f}.")
        return cleaned


class CounterOfferForm(BootstrapMixin, forms.Form):
    new_offer = forms.DecimalField(label="Your new offer (৳)", required=False, min_value=1, decimal_places=2,
                                   widget=forms.NumberInput(attrs={"step": 1}))
    note = forms.CharField(required=False, max_length=255, widget=forms.TextInput(attrs={"placeholder": "Optional note"}))


class ProviderPriceForm(BootstrapMixin, forms.Form):
    amount = forms.DecimalField(label="Proposed price (৳)", min_value=0, decimal_places=2)
    note = forms.CharField(required=False, max_length=255)


class SimulatedBkashForm(BootstrapMixin, forms.Form):
    wallet_number = forms.CharField(label="bKash account number", max_length=14,
                                    widget=forms.TextInput(attrs={"placeholder": "01XXXXXXXXX", "inputmode": "numeric"}))
    pin = forms.CharField(label="PIN (demo: any 5 digits)", max_length=5, min_length=5,
                          widget=forms.PasswordInput(attrs={"inputmode": "numeric", "placeholder": "•••••"}))

    def clean_wallet_number(self):
        return clean_bd_phone(self.cleaned_data["wallet_number"])

    def clean_pin(self):
        pin = self.cleaned_data["pin"]
        if not pin.isdigit():
            raise forms.ValidationError("PIN must be 5 digits.")
        return pin


class ReviewForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Review
        fields = ["rating", "comment"]
        widgets = {"rating": forms.RadioSelect, "comment": forms.Textarea(attrs={"rows": 4, "placeholder": "How was the service?"})}


class MessageForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Message
        fields = ["body"]
        labels = {"body": ""}
        widgets = {"body": forms.TextInput(attrs={"placeholder": "Type a message…", "autocomplete": "off"})}

    def clean_body(self):
        body = self.cleaned_data["body"].strip()
        if not body:
            raise forms.ValidationError("Message cannot be empty.")
        return body


class SOSForm(BootstrapMixin, forms.Form):
    category = forms.ModelChoiceField(queryset=ServiceCategory.objects.filter(is_emergency=True),
                                      label="What do you need?", empty_label=None)
    service_location = forms.CharField(label="Where?", max_length=255)
    contact_phone = forms.CharField(label="Phone number", max_length=20)
    problem_description = forms.CharField(label="Short note", required=False,
                                          widget=forms.Textarea(attrs={"rows": 2, "placeholder": "e.g. Elderly patient, breathing difficulty"}))
    latitude = forms.FloatField(required=False, widget=forms.HiddenInput)
    longitude = forms.FloatField(required=False, widget=forms.HiddenInput)

    def clean_contact_phone(self):
        return clean_bd_phone(self.cleaned_data["contact_phone"])
