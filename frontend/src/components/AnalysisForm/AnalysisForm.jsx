import { useEffect, useState } from "react";

import { createAnalysis } from "../../api/client";
import { getErrorMessage } from "../../utils/errors";
import { PrivateDocsPanel } from "../PrivateDocsPanel/PrivateDocsPanel";
import "./AnalysisForm.css";

const SUGGESTED_REGIONS = [
  "North America",
  "Western Europe",
  "South Asia",
  "Southeast Asia",
];

const SUGGESTED_PRICE_BANDS = ["budget", "mid-range", "premium", "enterprise"];
const MAX_REGIONS = 5;

export function AnalysisForm({ onCreated, prefill = null }) {
  const [product, setProduct] = useState("");
  const [priceBand, setPriceBand] = useState("mid-range");
  const [targetCustomer, setTargetCustomer] = useState("");
  const [regions, setRegions] = useState(["North America", "Western Europe"]);
  const [customRegion, setCustomRegion] = useState("");
  const [selectedDocIds, setSelectedDocIds] = useState([]);
  const [error, setError] = useState(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!prefill) return;
    setProduct(prefill.product ?? "");
    setPriceBand(prefill.price_band ?? "mid-range");
    setTargetCustomer(prefill.target_customer ?? "");
    setRegions(
      Array.isArray(prefill.regions) && prefill.regions.length > 0
        ? [...prefill.regions]
        : ["North America", "Western Europe"]
    );
    setCustomRegion("");
    setError(null);
  }, [prefill]);

  function toggleRegion(region) {
    setError(null);
    setRegions((prev) => {
      if (prev.includes(region)) {
        return prev.filter((item) => item !== region);
      }
      if (prev.length >= MAX_REGIONS) {
        setError(`You can compare up to ${MAX_REGIONS} regions per analysis.`);
        return prev;
      }
      return [...prev, region];
    });
  }

  function addCustomRegion() {
    const trimmed = customRegion.trim();
    if (!trimmed) return;
    setError(null);
    if (regions.includes(trimmed)) {
      setCustomRegion("");
      return;
    }
    if (regions.length >= MAX_REGIONS) {
      setError(`You can compare up to ${MAX_REGIONS} regions per analysis.`);
      return;
    }
    setRegions((prev) => [...prev, trimmed]);
    setCustomRegion("");
  }

  function handleCustomRegionKeyDown(event) {
    if (event.key === "Enter") {
      event.preventDefault();
      addCustomRegion();
    }
  }

  async function handleSubmit(event) {
    event.preventDefault();
    setError(null);

    const cleanedProduct = product.trim();
    const cleanedPriceBand = priceBand.trim();
    const cleanedCustomer = targetCustomer.trim();
    const pendingCustom = customRegion.trim();
    const finalRegions =
      pendingCustom && !regions.includes(pendingCustom)
        ? [...regions, pendingCustom]
        : regions;

    if (!cleanedProduct) {
      setError("Please enter a product name or description.");
      return;
    }
    if (!cleanedPriceBand) {
      setError("Please enter a price band.");
      return;
    }
    if (!cleanedCustomer) {
      setError("Please enter a target customer segment.");
      return;
    }
    if (finalRegions.length === 0) {
      setError("Please select or add at least one target region.");
      return;
    }
    if (finalRegions.length > MAX_REGIONS) {
      setError(`Please select at most ${MAX_REGIONS} target regions per analysis.`);
      return;
    }

    setSubmitting(true);
    try {
      const created = await createAnalysis({
        product: cleanedProduct,
        price_band: cleanedPriceBand,
        target_customer: cleanedCustomer,
        regions: finalRegions,
        ...(selectedDocIds.length > 0 ? { document_ids: selectedDocIds } : {}),
      });
      onCreated(created);
      setProduct("");
      setTargetCustomer("");
      setCustomRegion("");
      setSelectedDocIds([]);
    } catch (err) {
      setError(getErrorMessage(err, "Failed to create analysis."));
    } finally {
      setSubmitting(false);
    }
  }

  const customRegionsOnly = regions.filter(
    (region) => !SUGGESTED_REGIONS.includes(region)
  );

  return (
    <form className="card analysis-form" onSubmit={handleSubmit} noValidate>
      <div className="section-header">
        <h2>New Market-Entry Analysis</h2>
        <p className="muted-text">
          Define your product, positioning, and target regions to launch evidence-backed
          research.
        </p>
      </div>

      <div className="form-grid">
        <div className="form-field form-field--full">
          <label htmlFor="product-input">Product</label>
          <input
            id="product-input"
            name="product"
            type="text"
            value={product}
            onChange={(e) => setProduct(e.target.value)}
            placeholder="e.g. Insulated reusable water bottle"
            disabled={submitting}
            required
          />
        </div>

        <div className="form-field">
          <label htmlFor="price-band-input">Price Band</label>
          <input
            id="price-band-input"
            name="price_band"
            type="text"
            value={priceBand}
            onChange={(e) => setPriceBand(e.target.value)}
            placeholder="e.g. mid-range or $25-$45"
            disabled={submitting}
            required
          />
          <div className="chip-row" aria-label="Suggested price bands">
            {SUGGESTED_PRICE_BANDS.map((preset) => (
              <button
                key={preset}
                type="button"
                className={`chip ${priceBand === preset ? "chip--selected" : ""}`}
                onClick={() => setPriceBand(preset)}
                disabled={submitting}
              >
                {preset}
              </button>
            ))}
          </div>
        </div>

        <div className="form-field">
          <label htmlFor="target-customer-input">Target Customer</label>
          <input
            id="target-customer-input"
            name="target_customer"
            type="text"
            value={targetCustomer}
            onChange={(e) => setTargetCustomer(e.target.value)}
            placeholder="e.g. Urban commuters and gym-goers"
            disabled={submitting}
            required
          />
        </div>

        <div className="form-field form-field--full">
          <label htmlFor="custom-region-input">Target Regions</label>
          <div className="chip-row" role="group" aria-label="Suggested target regions">
            {SUGGESTED_REGIONS.map((region) => {
              const selected = regions.includes(region);
              return (
                <button
                  key={region}
                  type="button"
                  className={`chip ${selected ? "chip--selected" : ""}`}
                  onClick={() => toggleRegion(region)}
                  aria-pressed={selected}
                  disabled={submitting}
                >
                  {selected ? `✓ ${region}` : region}
                </button>
              );
            })}
            {customRegionsOnly.map((region) => (
              <button
                key={region}
                type="button"
                className="chip chip--selected"
                onClick={() => toggleRegion(region)}
                aria-pressed={true}
                disabled={submitting}
                title="Click to remove region"
              >
                {`✓ ${region} ×`}
              </button>
            ))}
          </div>

          <div className="inline-add">
            <input
              id="custom-region-input"
              type="text"
              value={customRegion}
              onChange={(e) => setCustomRegion(e.target.value)}
              onKeyDown={handleCustomRegionKeyDown}
              placeholder="Add another region (e.g. Latin America)"
              disabled={submitting}
            />
            <button
              type="button"
              className="btn-secondary"
              onClick={addCustomRegion}
              disabled={submitting || !customRegion.trim()}
            >
              Add Region
            </button>
          </div>
          <p className="muted-text">
            Preset regions include built-in sample datasets; custom regions are
            researched via live web search.
          </p>
        </div>
      </div>

      <PrivateDocsPanel
        selectedDocIds={selectedDocIds}
        onChangeSelected={setSelectedDocIds}
      />

      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}

      <div className="form-actions">
        <span className="muted-text">
          {regions.length} / {MAX_REGIONS} {regions.length === 1 ? "region" : "regions"}{" "}
          selected
        </span>
        <button type="submit" className="btn-primary" disabled={submitting}>
          {submitting ? "Starting Analysis..." : "Start Analysis"}
        </button>
      </div>
    </form>
  );
}
