import { useMemo, useState } from "react";
import Box from "@mui/material/Box";
import FormControl from "@mui/material/FormControl";
import FormControlLabel from "@mui/material/FormControlLabel";
import FormLabel from "@mui/material/FormLabel";
import MenuItem from "@mui/material/MenuItem";
import Radio from "@mui/material/Radio";
import RadioGroup from "@mui/material/RadioGroup";
import TextField from "@mui/material/TextField";

const API_BASE_URL = import.meta.env.VITE_API_URL?.trim();

const urgencyOptions = [
  { value: "low", label: "Low" },
  { value: "medium", label: "Medium" },
  { value: "high", label: "High" },
];

const businessImpactOptions = [
  { value: "revenue_generating", label: "Revenue generating" },
  { value: "cost_saving", label: "Cost saving" },
  { value: "operational_necessity", label: "Operational necessity" },
  { value: "nice_to_have", label: "Nice to have" },
];

const renewalFrequencyOptions = [
  { value: "monthly", label: "Monthly" },
  { value: "annual", label: "Annual" },
  { value: "other", label: "Other" },
];

const booleanFieldNames = new Set([
  "is_renewal",
  "is_budgeted",
  "vendor_selected",
  "is_recurring_cost",
]);

const currencyFormatter = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
});

const initialFormValues = {
  requester_name: "",
  department: "",
  submission_date: new Date().toISOString().slice(0, 10),
  item_service_name: "",
  description: "",
  unit_cost: "",
  quantity: "1",
  is_renewal: false,
  original_contract_start_date: "",
  last_renewal_date: "",
  contract_length_months: "12",
  renewal_frequency: "annual",
  previous_cost: "",
  current_cost: "",
  reason_for_purchase: "",
  urgency: "medium",
  business_impact: "operational_necessity",
  service_purpose: "",
  deliverables_received: "",
  number_of_users: "1",
  usage_volume: "",
  is_budgeted: true,
  vendor_selected: true,
  vendor_name: "",
  is_recurring_cost: true,
};

const initialState = {
  values: initialFormValues,
  submitStatus: "idle",
  submitError: null,
  submittedResponse: null,
};

function toFiniteNumberOrNull(value) {
  if (String(value).trim() === "") {
    return null;
  }

  const numberValue = Number(value);
  return Number.isFinite(numberValue) ? numberValue : null;
}

function requiredString(value, fieldName, maxLength) {
  const text = value.trim();

  if (!text) {
    throw new Error(`${fieldName} is required.`);
  }

  if (maxLength && text.length > maxLength) {
    throw new Error(`${fieldName} must be ${maxLength} characters or fewer.`);
  }

  return text;
}

function optionalString(value, fieldName, maxLength) {
  const text = value.trim();

  if (!text) {
    return undefined;
  }

  if (maxLength && text.length > maxLength) {
    throw new Error(`${fieldName} must be ${maxLength} characters or fewer.`);
  }

  return text;
}

function requiredNumber(value, fieldName, minValue) {
  if (String(value).trim() === "") {
    throw new Error(`${fieldName} is required.`);
  }

  const numberValue = Number(value);

  if (!Number.isFinite(numberValue)) {
    throw new Error(`${fieldName} must be a valid number.`);
  }

  if (minValue !== undefined && numberValue < minValue) {
    throw new Error(`${fieldName} must be at least ${minValue}.`);
  }

  return numberValue;
}

function optionalNumber(value, fieldName, minValue) {
  if (String(value).trim() === "") {
    return undefined;
  }

  return requiredNumber(value, fieldName, minValue);
}

function requiredInteger(value, fieldName, minValue) {
  const numberValue = requiredNumber(value, fieldName, minValue);

  if (!Number.isInteger(numberValue)) {
    throw new Error(`${fieldName} must be a whole number.`);
  }

  return numberValue;
}

function optionalInteger(value, fieldName, minValue) {
  if (String(value).trim() === "") {
    return undefined;
  }

  return requiredInteger(value, fieldName, minValue);
}

function buildPayload(values) {
  const payload = {
    requester_name: requiredString(values.requester_name, "Requester name", 120),
    department: requiredString(values.department, "Department", 120),
    item_service_name: requiredString(values.item_service_name, "Item or service name", 200),
    description: requiredString(values.description, "Description"),
    unit_cost: requiredNumber(values.unit_cost, "Unit cost", 0),
    quantity: requiredInteger(values.quantity, "Quantity", 1),
    is_renewal: values.is_renewal,
    reason_for_purchase: requiredString(values.reason_for_purchase, "Reason for purchase"),
    urgency: values.urgency,
    business_impact: values.business_impact,
    service_purpose: requiredString(values.service_purpose, "Service purpose"),
    deliverables_received: requiredString(
      values.deliverables_received,
      "Deliverables received",
    ),
    number_of_users: requiredInteger(values.number_of_users, "Number of users", 1),
    is_budgeted: values.is_budgeted,
    vendor_selected: values.vendor_selected,
    is_recurring_cost: values.is_recurring_cost,
  };

  if (values.is_renewal) {
    if (values.original_contract_start_date) {
      payload.original_contract_start_date = values.original_contract_start_date;
    }

    if (values.last_renewal_date) {
      payload.last_renewal_date = values.last_renewal_date;
    }

    const contractLength = optionalInteger(
      values.contract_length_months,
      "Contract length months",
      1,
    );
    const previousCost = optionalNumber(values.previous_cost, "Previous cost", 0);
    const currentCost = optionalNumber(values.current_cost, "Current cost", 0);

    if (contractLength !== undefined) {
      payload.contract_length_months = contractLength;
    }

    if (values.renewal_frequency) {
      payload.renewal_frequency = values.renewal_frequency;
    }

    if (previousCost !== undefined) {
      payload.previous_cost = previousCost;
    }

    if (currentCost !== undefined) {
      payload.current_cost = currentCost;
    }
  }

  const usageVolume = optionalString(values.usage_volume, "Usage volume");

  if (usageVolume) {
    payload.usage_volume = usageVolume;
  }

  if (values.vendor_selected) {
    const vendorName = requiredString(
      values.vendor_name,
      "Vendor name",
      200,
    );

    payload.vendor_name = vendorName;
  }

  return payload;
}

function getApiUrl(path) {
  if (!API_BASE_URL) {
    throw new Error("VITE_API_URL is not configured.");
  }

  return `${API_BASE_URL.replace(/\/+$/, "")}${path}`;
}

function BooleanRadioGroup({ label, name, value, onChange }) {
  const labelId = `${name}-label`;

  return (
    <FormControl component="fieldset">
      <FormLabel id={labelId}>{label}</FormLabel>
      <RadioGroup
        row
        aria-labelledby={labelId}
        name={name}
        value={String(value)}
        onChange={onChange}
      >
        <FormControlLabel value="true" control={<Radio />} label="Yes" />
        <FormControlLabel value="false" control={<Radio />} label="No" />
      </RadioGroup>
    </FormControl>
  );
}

export default function ProcurementRequestForm() {
  const [formState, setFormState] = useState(initialState);
  const { values, submitStatus, submitError, submittedResponse } = formState;
  const totalCost = useMemo(() => {
    const unitCost = toFiniteNumberOrNull(values.unit_cost);
    const quantity = toFiniteNumberOrNull(values.quantity);

    if (unitCost === null || quantity === null) {
      return "";
    }

    return currencyFormatter.format(unitCost * quantity);
  }, [values.quantity, values.unit_cost]);

  const percentIncrease = useMemo(() => {
    const previousCost = toFiniteNumberOrNull(values.previous_cost);
    const currentCost = toFiniteNumberOrNull(values.current_cost);

    if (previousCost === null || currentCost === null || previousCost <= 0) {
      return "";
    }

    return `${(((currentCost - previousCost) / previousCost) * 100).toFixed(2)}%`;
  }, [values.current_cost, values.previous_cost]);

  const costPerUser = useMemo(() => {
    const unitCost = toFiniteNumberOrNull(values.unit_cost);
    const quantity = toFiniteNumberOrNull(values.quantity);
    const numberOfUsers = toFiniteNumberOrNull(values.number_of_users);

    if (
      unitCost === null ||
      quantity === null ||
      numberOfUsers === null ||
      numberOfUsers <= 0
    ) {
      return "";
    }

    return currencyFormatter.format((unitCost * quantity) / numberOfUsers);
  }, [values.number_of_users, values.quantity, values.unit_cost]);

  function handleChange(event) {
    const { name, type, checked, value } = event.target;
    const nextValue =
      type === "checkbox"
        ? checked
        : booleanFieldNames.has(name)
          ? value === "true"
          : value;

    setFormState((current) => ({
      ...current,
      values: {
        ...current.values,
        [name]: nextValue,
      },
      submitStatus: "idle",
      submitError: null,
    }));
  }

  async function handleSubmit(event) {
    event.preventDefault();

    let payload;

    try {
      payload = buildPayload(values);
    } catch (error) {
      setFormState((current) => ({
        ...current,
        submitStatus: "error",
        submitError: error.message,
      }));
      return;
    }

    setFormState((current) => ({
      ...current,
      submitStatus: "submitting",
      submitError: null,
      submittedResponse: null,
    }));

    try {
      const response = await fetch(getApiUrl("/submit-request"), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify(payload),
      });

      if (!response.ok) {
        throw new Error(`Request failed with status ${response.status}.`);
      }

      const submittedResponse = response.headers
        .get("Content-Type")
        ?.includes("application/json")
        ? await response.json()
        : null;

      setFormState((current) => ({
        ...current,
        submitStatus: "success",
        submittedResponse,
      }));
    } catch (error) {
      setFormState((current) => ({
        ...current,
        submitStatus: "error",
        submitError: error.message,
      }));
    }
  }

  return (
    <main className="procurement-shell">
      <header className="page-header">
        <div>
          <p className="eyebrow">Procurement Decision Tool</p>
          <h1>Purchase request intake</h1>
        </div>
      </header>

      <form className="procurement-form" onSubmit={handleSubmit}>
        <section className="form-section">
          <div className="section-heading">
            <span>3.1</span>
            <h2>Basic Information</h2>
          </div>

          <Box className="field-grid">
            <TextField
              label="Requester Name"
              name="requester_name"
              required
              fullWidth
              value={values.requester_name}
              onChange={handleChange}
              slotProps={{ htmlInput: { maxLength: 120 } }}
            />

            <TextField
              label="Department"
              name="department"
              required
              fullWidth
              value={values.department}
              onChange={handleChange}
              slotProps={{ htmlInput: { maxLength: 120 } }}
            />

            <TextField
              label="Submission Date"
              name="submission_date"
              type="date"
              fullWidth
              value={values.submission_date}
              slotProps={{
                input: { readOnly: true },
                inputLabel: { shrink: true },
              }}
              sx={{ gridColumn: "1 / -1" }}
            />
          </Box>
        </section>

        <section className="form-section">
          <div className="section-heading">
            <span>3.2</span>
            <h2>Procurement Details</h2>
          </div>

          <Box className="field-grid">
            <TextField
              label="Item / Service Name"
              name="item_service_name"
              required
              fullWidth
              value={values.item_service_name}
              onChange={handleChange}
              slotProps={{ htmlInput: { maxLength: 200 } }}
              sx={{ gridColumn: "1 / -1" }}
            />

            <TextField
              label="Description"
              name="description"
              required
              fullWidth
              multiline
              rows={4}
              value={values.description}
              onChange={handleChange}
              sx={{ gridColumn: "1 / -1" }}
            />

            <TextField
              label="Unit Cost"
              name="unit_cost"
              type="number"
              required
              fullWidth
              value={values.unit_cost}
              onChange={handleChange}
              slotProps={{ htmlInput: { min: 0, step: "0.01" } }}
            />

            <TextField
              label="Quantity"
              name="quantity"
              type="number"
              required
              fullWidth
              value={values.quantity}
              onChange={handleChange}
              slotProps={{ htmlInput: { min: 1, step: 1 } }}
            />

            <TextField
              label="Total Cost"
              name="total_cost"
              fullWidth
              value={totalCost}
              slotProps={{ input: { readOnly: true } }}
              sx={{ gridColumn: "1 / -1" }}
            />
          </Box>
        </section>

        <section className="form-section">
          <div className="section-heading">
            <span>3.3</span>
            <h2>Contract & Renewal Information</h2>
          </div>

          <Box>
            <Box sx={{ mb: 2 }}>
              <BooleanRadioGroup
                label="Is this a renewal?"
                name="is_renewal"
                value={values.is_renewal}
                onChange={handleChange}
              />
            </Box>

            {values.is_renewal ? (
              <Box
                className="field-grid"
                sx={{
                  mt: 2,
                  pt: 2,
                  borderTop: "1px dashed rgba(23, 33, 29, 0.35)",
                }}
              >
                <TextField
                  label="Original contract start date"
                  name="original_contract_start_date"
                  type="date"
                  fullWidth
                  value={values.original_contract_start_date}
                  onChange={handleChange}
                  slotProps={{ inputLabel: { shrink: true } }}
                />

                <TextField
                  label="Last renewal date"
                  name="last_renewal_date"
                  type="date"
                  fullWidth
                  value={values.last_renewal_date}
                  onChange={handleChange}
                  slotProps={{ inputLabel: { shrink: true } }}
                />

                <TextField
                  label="Contract length (months)"
                  name="contract_length_months"
                  type="number"
                  fullWidth
                  value={values.contract_length_months}
                  onChange={handleChange}
                  slotProps={{ htmlInput: { min: 1, step: 1 } }}
                />

                <TextField
                  select
                  label="Renewal frequency"
                  name="renewal_frequency"
                  fullWidth
                  value={values.renewal_frequency}
                  onChange={handleChange}
                >
                  {renewalFrequencyOptions.map((option) => (
                    <MenuItem key={option.value} value={option.value}>
                      {option.label}
                    </MenuItem>
                  ))}
                </TextField>

                <TextField
                  label="Previous cost"
                  name="previous_cost"
                  type="number"
                  fullWidth
                  value={values.previous_cost}
                  onChange={handleChange}
                  slotProps={{ htmlInput: { min: 0, step: "0.01" } }}
                />

                <TextField
                  label="Current cost"
                  name="current_cost"
                  type="number"
                  fullWidth
                  value={values.current_cost}
                  onChange={handleChange}
                  slotProps={{ htmlInput: { min: 0, step: "0.01" } }}
                />

                <TextField
                  label="% increase"
                  name="percent_increase"
                  fullWidth
                  value={percentIncrease}
                  slotProps={{ input: { readOnly: true } }}
                  sx={{ gridColumn: "1 / -1" }}
                />
              </Box>
            ) : null}
          </Box>
        </section>

        <section className="form-section">
          <div className="section-heading">
            <span>3.4</span>
            <h2>Business Justification</h2>
          </div>

          <Box className="field-grid">
            <TextField
              label="Reason for purchase"
              name="reason_for_purchase"
              required
              fullWidth
              multiline
              rows={4}
              value={values.reason_for_purchase}
              onChange={handleChange}
              sx={{ gridColumn: "1 / -1" }}
            />

            <FormControl component="fieldset">
              <FormLabel id="urgency-label">Urgency</FormLabel>
              <RadioGroup
                row
                aria-labelledby="urgency-label"
                name="urgency"
                value={values.urgency}
                onChange={handleChange}
              >
                {urgencyOptions.map((option) => (
                  <FormControlLabel
                    key={option.value}
                    value={option.value}
                    control={<Radio />}
                    label={option.label}
                  />
                ))}
              </RadioGroup>
            </FormControl>

            <FormControl component="fieldset" sx={{ gridColumn: "1 / -1" }}>
              <FormLabel id="business-impact-label">Business impact</FormLabel>
              <RadioGroup
                aria-labelledby="business-impact-label"
                name="business_impact"
                value={values.business_impact}
                onChange={handleChange}
              >
                {businessImpactOptions.map((option) => (
                  <FormControlLabel
                    key={option.value}
                    value={option.value}
                    control={<Radio />}
                    label={option.label}
                  />
                ))}
              </RadioGroup>
            </FormControl>
          </Box>
        </section>

        <section className="form-section">
          <div className="section-heading">
            <span>3.5</span>
            <h2>Value Assessment</h2>
          </div>

          <Box className="field-grid">
            <TextField
              label="What is this service for?"
              name="service_purpose"
              required
              fullWidth
              multiline
              rows={4}
              value={values.service_purpose}
              onChange={handleChange}
              sx={{ gridColumn: "1 / -1" }}
            />

            <TextField
              label="What do you receive? (features, deliverables, access, etc.)"
              name="deliverables_received"
              required
              fullWidth
              multiline
              rows={4}
              value={values.deliverables_received}
              onChange={handleChange}
              sx={{ gridColumn: "1 / -1" }}
            />

            <TextField
              label="Number of users"
              name="number_of_users"
              type="number"
              required
              fullWidth
              value={values.number_of_users}
              onChange={handleChange}
              slotProps={{ htmlInput: { min: 1, step: 1 } }}
            />

            <TextField
              label="Usage volume"
              name="usage_volume"
              fullWidth
              value={values.usage_volume}
              onChange={handleChange}
            />

            <TextField
              label="Cost per user"
              name="cost_per_user"
              fullWidth
              value={costPerUser}
              slotProps={{ input: { readOnly: true } }}
              sx={{ gridColumn: "1 / -1" }}
            />
          </Box>
        </section>

        <section className="form-section">
          <div className="section-heading">
            <span>3.6</span>
            <h2>Risk & Compliance</h2>
          </div>

          <Box className="field-grid">
            <BooleanRadioGroup
              label="Is this budgeted?"
              name="is_budgeted"
              value={values.is_budgeted}
              onChange={handleChange}
            />

            <BooleanRadioGroup
              label="Vendor selected?"
              name="vendor_selected"
              value={values.vendor_selected}
              onChange={handleChange}
            />

            {values.vendor_selected ? (
              <TextField
                label="Vendor name"
                name="vendor_name"
                required
                fullWidth
                value={values.vendor_name}
                onChange={handleChange}
                slotProps={{ htmlInput: { maxLength: 200 } }}
                sx={{ gridColumn: "1 / -1" }}
              />
            ) : null}

            <Box sx={{ gridColumn: "1 / -1" }}>
              <BooleanRadioGroup
                label="Is this a recurring cost?"
                name="is_recurring_cost"
                value={values.is_recurring_cost}
                onChange={handleChange}
              />
            </Box>
          </Box>
        </section>

        <footer className="form-actions">
          <span role="status" aria-live="polite">
            {submitStatus === "success"
              ? submittedResponse
                ? "Request submitted."
                : "Request submitted with no response body."
              : submitError || ""}
          </span>
          <button type="submit" disabled={submitStatus === "submitting"}>
            {submitStatus === "submitting" ? "Submitting" : "Submit request"}
          </button>
        </footer>
      </form>
    </main>
  );
}
