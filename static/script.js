// --- Global variable to store bank data ---
let allBanksData = [];

// --- Map Initialization ---
let map = null;
let markersLayer = null;

function initMap() {
    if (map) { map.remove(); }
    map = L.map('map').setView([31.1471, 75.3412], 7); // Center on Punjab
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
        maxZoom: 19,
        attribution: '© OpenStreetMap contributors'
    }).addTo(map);
    markersLayer = L.layerGroup().addTo(map);
}

// --- Populate Bank Dropdown ---
function populateBankDropdown(banks) {
    const bankSelect = document.getElementById('bank_select');
    // Clear previous options except the default placeholder
    bankSelect.innerHTML = '<option value="" disabled selected>-- Select Blood Bank --</option>';

    if (!banks || banks.length === 0) {
        bankSelect.options[0].textContent = "-- No Banks Loaded --";
        return;
    }

    // Sort banks alphabetically by name
    banks.sort((a, b) => a.bank_name.localeCompare(b.bank_name));

    banks.forEach(bank => {
        const option = document.createElement('option');
        // Store the bank_id as the value for easy lookup
        option.value = bank.bank_id;
        option.textContent = `${bank.bank_name} (${bank.city})`; // Show name and city
        bankSelect.appendChild(option);
    });
}

// --- Fetch Banks on Page Load ---
async function fetchAndPopulateBanks() {
    const bankSelect = document.getElementById('bank_select');
    try {
        const response = await fetch('/get_banks');
        if (!response.ok) {
            throw new Error(`HTTP error! status: ${response.status}`);
        }
        allBanksData = await response.json(); // Store fetched data globally
        populateBankDropdown(allBanksData);
    } catch (error) {
        console.error("Error fetching bank list:", error);
        if (bankSelect) {
             bankSelect.innerHTML = '<option value="" disabled selected>-- Error Loading Banks --</option>';
        }
         // Optionally display an error message to the user
         const errorMessage = document.getElementById('error-message');
         if(errorMessage) errorMessage.textContent = "Failed to load blood bank list.";
    }
}


// --- Run Initialization Tasks ---
document.addEventListener('DOMContentLoaded', () => {
    initMap();
    fetchAndPopulateBanks(); // Fetch banks AFTER map is ready
});

// --- Form Submission Logic ---
document.getElementById('match-form').addEventListener('submit', function(event) {
    event.preventDefault();

    // Get selected values
    const selectedBankId = document.getElementById('bank_select').value; // Get the ID
    const selectedBloodType = document.getElementById('blood_type').value;
    const units = document.getElementById('units').value;

    // Get DOM elements
    const statusMessage = document.getElementById('status-message');
    const resultsTable = document.getElementById('results-table');
    const resultsBody = resultsTable.getElementsByTagName('tbody')[0];
    const errorMessage = document.getElementById('error-message');

    // Reset UI
    resultsBody.innerHTML = '';
    errorMessage.textContent = '';
    resultsTable.style.display = 'none';
    statusMessage.textContent = 'Searching for donors...';
    statusMessage.style.display = 'block';
    if (markersLayer) { markersLayer.clearLayers(); }

    // --- Find selected bank's coordinates ---
    const selectedBank = allBanksData.find(bank => bank.bank_id === selectedBankId);

    if (!selectedBank) {
        errorMessage.textContent = "Please select a valid blood bank.";
        statusMessage.style.display = 'none';
        return; // Stop if no valid bank selected
    }
    const latitude = selectedBank.latitude;
    const longitude = selectedBank.longitude;
    const selectedBankName = selectedBank.bank_name; // Get name for map popup

    // Prepare data for API
    const requestData = {
        latitude: latitude,
        longitude: longitude,
        required_blood_type: selectedBloodType,
        required_units: parseInt(units) // Keep units if needed later
    };

    // --- API Call ---
    fetch('/match', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', },
        body: JSON.stringify(requestData),
    })
    .then(response => {
        if (!response.ok) {
            return response.json().then(err => { throw new Error(err.error || `HTTP error! Status: ${response.status}`) });
        }
        return response.json();
    })
    .then(matches => {
        statusMessage.style.display = 'none';

        if (!map || !markersLayer) { return; } // Map check

        // Add marker for the selected bank's location
        const bankLatLng = [requestData.latitude, requestData.longitude];
        L.marker(bankLatLng, {
            icon: L.icon({
                iconUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.7.1/images/marker-icon-2x-red.png',
                shadowUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.7.1/images/marker-shadow.png',
                iconSize: [25, 41], iconAnchor: [12, 41], popupAnchor: [1, -34], shadowSize: [41, 41]
            })
        })
        .addTo(markersLayer)
        .bindPopup(`<b>${selectedBankName}</b><br>Need: ${requestData.required_blood_type}`); // Use bank name

        // Process matches
        if (matches && matches.length > 0) {
            resultsTable.style.display = 'table';
            let donorMarkers = [];

            matches.forEach(donor => {
                // Add row to table (ensure all keys exist or use defaults)
                let row = resultsBody.insertRow();
                row.insertCell(0).textContent = donor.donor_id || 'N/A';
                row.insertCell(1).textContent = donor.blood_type || 'N/A';
                row.insertCell(2).textContent = donor.distance_km?.toFixed(2) || 'N/A'; // Optional chaining for safety
                row.insertCell(3).textContent = donor.latitude?.toFixed(4) || 'N/A';
                row.insertCell(4).textContent = donor.longitude?.toFixed(4) || 'N/A';
                row.insertCell(5).textContent = donor.cluster !== undefined ? donor.cluster : 'N/A';
                row.insertCell(6).textContent = donor.contact_phone || 'N/A'; // Add Contact

                // Add donor marker to map
                if (donor.latitude && donor.longitude) {
                    const donorLatLng = [donor.latitude, donor.longitude];
                    donorMarkers.push(donorLatLng);
                    L.marker(donorLatLng)
                     .addTo(markersLayer)
                     .bindPopup(`<b>Donor:</b> ${donor.donor_id || 'N/A'}<br><b>Type:</b> ${donor.blood_type || 'N/A'}<br><b>Dist:</b> ${donor.distance_km?.toFixed(2) + ' km' || 'N/A'}`);
                }
            });

            // Fit map bounds
             if (donorMarkers.length > 0) {
                let bounds = L.latLngBounds(donorMarkers).extend(bankLatLng);
                map.fitBounds(bounds, { padding: [50, 50] });
             } else { map.setView(bankLatLng, 13); }

        } else {
            statusMessage.textContent = 'No suitable donors found matching the criteria.';
            statusMessage.style.display = 'block';
            map.setView(bankLatLng, 10);
        }
    })
    .catch(error => {
        console.error('Error fetching matches:', error);
        statusMessage.style.display = 'none';
        errorMessage.textContent = `Error finding matches: ${error.message}`;
    });
});