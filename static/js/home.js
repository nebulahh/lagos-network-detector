/* Home quick-check form. */
(function () {
  "use strict";

  document.addEventListener("DOMContentLoaded", function () {
    const NW = window.NetWatch;
    const form = document.getElementById("quick-check");
    if (!form) return;

    const areaInput = document.getElementById("home-area");
    const latInput = document.getElementById("home-lat");
    const lonInput = document.getElementById("home-lon");
    const locate = document.getElementById("home-locate");
    const note = document.getElementById("home-location-note");
    let coords = null;

    function clearCoords(message) {
      coords = null;
      latInput.value = "";
      lonInput.value = "";
      if (message) note.textContent = message;
    }

    areaInput.addEventListener("input", function () {
      if (coords) clearCoords("Use an area name, or tap the pin to check near you.");
    });

    locate.addEventListener("click", function () {
      if (!navigator.geolocation) {
        note.textContent = "Location is not available in this browser. Pick an area instead.";
        areaInput.focus();
        return;
      }
      locate.classList.add("is-locating");
      locate.disabled = true;
      note.textContent = "Finding your location…";
      navigator.geolocation.getCurrentPosition(
        function (position) {
          locate.classList.remove("is-locating");
          locate.disabled = false;
          coords = {
            lat: position.coords.latitude.toFixed(6),
            lon: position.coords.longitude.toFixed(6)
          };
          latInput.value = coords.lat;
          lonInput.value = coords.lon;
          areaInput.value = "";
          note.textContent = "Using your current location. Coordinates are rounded before storage.";
          locate.setAttribute("aria-pressed", "true");
        },
        function () {
          locate.classList.remove("is-locating");
          locate.disabled = false;
          note.textContent = "We couldn't get your location. Pick an area instead.";
          areaInput.focus();
        },
        { enableHighAccuracy: false, timeout: 12000, maximumAge: 60000 }
      );
    });

    form.addEventListener("submit", function (event) {
      event.preventDefault();
      const carrier = NW.selectedCarrier();
      if (!carrier) {
        note.textContent = "Choose a carrier first.";
        return;
      }
      const params = new URLSearchParams();
      params.set("carrier", carrier);
      if (coords) {
        params.set("lat", coords.lat);
        params.set("lon", coords.lon);
      } else {
        const area = areaInput.value.trim();
        if (!area) {
          note.textContent = "Enter an area, or tap the pin to use your location.";
          areaInput.focus();
          return;
        }
        params.set("area_name", area);
      }
      window.location.assign("/coverage.html?" + params.toString());
    });
  });
})();
