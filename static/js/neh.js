/* NEH small helpers: maps, location, chat refresh. Plain JavaScript, no frameworks. */
(function () {
  "use strict";
  var DHAKA = [23.7808, 90.4000];

  function tileLayer() {
    return L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19, attribution: "&copy; OpenStreetMap contributors"
    });
  }

  function pinIcon(color) {
    return L.divIcon({
      className: "",
      html: '<div style="width:28px;height:28px;border-radius:50% 50% 50% 0;transform:rotate(-45deg);background:' + color +
            ';border:3px solid #fff;box-shadow:0 2px 6px rgba(0,0,0,.3)"></div>',
      iconSize: [28, 28], iconAnchor: [14, 28], popupAnchor: [0, -26]
    });
  }

  // Provider names are typed by users, so escape them before putting them in HTML
  function esc(text) {
    var div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML;
  }

  // Provider map: <div class="map" data-points='[...]' data-user-lat=".." data-user-lng=".."></div>
  window.NEH_initProviderMap = function (el) {
    if (!el || typeof L === "undefined") return;
    var points = JSON.parse(el.dataset.points || "[]");
    var map = L.map(el, { scrollWheelZoom: false }).setView(DHAKA, 12);
    tileLayer().addTo(map);
    var bounds = [];
    points.forEach(function (p) {
      var m = L.marker([p.lat, p.lng], { icon: pinIcon(p.available ? "#159A91" : "#94A3B8") }).addTo(map);
      m.bindPopup('<strong>' + esc(p.name) + '</strong><br><span class="text-muted">' + esc(p.category) + ' · ' + esc(p.location) +
                  '</span>' + (p.url ? '<br>★ ' + p.rating + '<br><a href="' + p.url + '">View profile</a>' : ''));
      bounds.push([p.lat, p.lng]);
    });
    if (el.dataset.userLat) {
      var u = [parseFloat(el.dataset.userLat), parseFloat(el.dataset.userLng)];
      L.circleMarker(u, { radius: 9, color: "#fff", weight: 3, fillColor: "#17365D", fillOpacity: 1 })
        .addTo(map).bindPopup("You are here");
      bounds.push(u);
    }
    if (bounds.length === 1) map.setView(bounds[0], 14);
    else if (bounds.length > 1) map.fitBounds(bounds, { padding: [30, 30] });
    setTimeout(function () { map.invalidateSize(); }, 200);
    return map;
  };

  // Location picker: click map to set hidden lat/lng inputs
  window.NEH_initPicker = function (el, latInput, lngInput) {
    if (!el || typeof L === "undefined") return;
    var lat = parseFloat(latInput.value), lng = parseFloat(lngInput.value);
    var has = !isNaN(lat) && !isNaN(lng);
    var map = L.map(el, { scrollWheelZoom: false }).setView(has ? [lat, lng] : DHAKA, has ? 15 : 12);
    tileLayer().addTo(map);
    var marker = has ? L.marker([lat, lng], { icon: pinIcon("#17365D") }).addTo(map) : null;
    function set(ll) {
      latInput.value = ll.lat.toFixed(6); lngInput.value = ll.lng.toFixed(6);
      if (marker) marker.setLatLng(ll); else marker = L.marker(ll, { icon: pinIcon("#17365D") }).addTo(map);
    }
    map.on("click", function (e) { set(e.latlng); });
    el._nehSet = function (ll) { set(ll); map.setView(ll, 15); };
    setTimeout(function () { map.invalidateSize(); }, 200);
  };

  // "Use my location" buttons: data-geo-target="picker-id" or data-geo-form="form-id"
  document.addEventListener("click", function (e) {
    var btn = e.target.closest("[data-use-location]");
    if (!btn) return;
    e.preventDefault();
    if (!navigator.geolocation) { alert("Your browser does not support location."); return; }
    var original = btn.innerHTML;
    btn.innerHTML = '<span class="spinner-border spinner-border-sm"></span> Locating…';
    navigator.geolocation.getCurrentPosition(function (pos) {
      btn.innerHTML = original;
      var lat = pos.coords.latitude, lng = pos.coords.longitude;
      var formId = btn.dataset.geoForm, pickerId = btn.dataset.geoTarget;
      if (pickerId) {
        var picker = document.getElementById(pickerId);
        if (picker && picker._nehSet) picker._nehSet(L.latLng(lat, lng));
      }
      if (formId) {
        var form = document.getElementById(formId);
        form.querySelector("[name=lat]").value = lat.toFixed(5);
        form.querySelector("[name=lng]").value = lng.toFixed(5);
        var sort = form.querySelector("[name=sort]");
        if (sort) sort.value = "nearest";
        form.submit();
      }
    }, function () {
      btn.innerHTML = original;
      alert("Could not get your location. Please allow location access or type your area.");
    }, { timeout: 10000 });
  });

  // Auto-submit filter forms when a checkbox/select changes
  document.querySelectorAll("form[data-autosubmit] select, form[data-autosubmit] input[type=checkbox]").forEach(function (el) {
    el.addEventListener("change", function () { el.form.submit(); });
  });

  // Chat: scroll to bottom + refresh every 8s to receive replies
  var chat = document.getElementById("chat-box");
  if (chat) {
    chat.scrollTop = chat.scrollHeight;
    var url = chat.dataset.refreshUrl;
    if (url) {
      setInterval(function () {
        fetch(url, { headers: { "X-Requested-With": "fetch" } })
          .then(function (r) { return r.ok ? r.text() : null; })
          .then(function (html) {
            if (html === null || html.trim() === chat.innerHTML.trim()) return;
            var atBottom = chat.scrollHeight - chat.scrollTop - chat.clientHeight < 60;
            chat.innerHTML = html;
            if (atBottom) chat.scrollTop = chat.scrollHeight;
          }).catch(function () {});
      }, 8000);
    }
  }

  // Confirm dangerous actions
  document.addEventListener("submit", function (e) {
    var msg = e.target.dataset.confirm;
    if (msg && !window.confirm(msg)) e.preventDefault();
  });

  // Bootstrap tooltips
  if (window.bootstrap) {
    document.querySelectorAll('[data-bs-toggle="tooltip"]').forEach(function (el) { new bootstrap.Tooltip(el); });
  }
})();
