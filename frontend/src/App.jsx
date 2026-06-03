import { useState, useEffect, useRef } from "react"

// In dev, use Vite proxy (/api → backend). Override with VITE_API_URL if needed.
const API_URL = import.meta.env.VITE_API_URL ?? ""
const POLL_MS = 2000
const POLL_MS_SLOW = 3000

async function apiFetch(path, options) {
  const res = await fetch(`${API_URL}${path}`, options)
  if (res.status === 404 && path.startsWith("/api/jobs")) {
    throw new Error(
      "Backend missing /api/jobs routes. Restart: cd truthlens/backend && source venv/bin/activate && uvicorn main:app --reload --port 8000"
    )
  }
  return res
}

const VERDICT_CONFIG = {
  Verified:   { color: "var(--green)", icon: "✓", label: "Verified" },
  Inaccurate: { color: "var(--amber)", icon: "⚠", label: "Inaccurate" },
  False:      { color: "var(--red)",   icon: "✕", label: "False" },
}

function ClaimCard({ r, index, isNew }) {
  const cfg = VERDICT_CONFIG[r.verdict] || VERDICT_CONFIG["False"]
  return (
    <div
      style={{
        background: "var(--surface)",
        border: "1px solid var(--border)",
        borderLeft: `3px solid ${cfg.color}`,
        borderRadius: 10,
        padding: "20px 20px 16px",
        animation: isNew ? "fadeInUp 0.45s ease both" : "none",
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 12, flexWrap: "wrap" }}>
        <span style={{
          fontFamily: "var(--font-mono)", fontSize: 11, color: "var(--muted)",
        }}>
          #{index + 1}
        </span>
        <span style={{
          background: `${cfg.color}18`,
          color: cfg.color,
          border: `1px solid ${cfg.color}40`,
          borderRadius: 20, padding: "3px 10px",
          fontSize: 12, fontWeight: 600, fontFamily: "var(--font-mono)",
        }}>
          {cfg.icon} {cfg.label}
        </span>
        {r.confidence && (
          <span style={{
            background: "var(--surface2)", color: "var(--muted)",
            borderRadius: 20, padding: "3px 10px", fontSize: 11, fontFamily: "var(--font-mono)",
          }}>
            {r.confidence} confidence
          </span>
        )}
      </div>
      <p style={{
        fontFamily: "var(--font-mono)", fontSize: 13, color: "rgba(232,232,240,0.75)",
        lineHeight: 1.6, marginBottom: 10, borderLeft: "2px solid var(--border)", paddingLeft: 10,
      }}>
        &ldquo;{r.claim}&rdquo;
      </p>
      <p style={{ fontSize: 13, color: "var(--text)", lineHeight: 1.6, marginBottom: r.correct_fact || r.source_url ? 10 : 0 }}>
        {r.explanation}
      </p>
      {r.correct_fact && (
        <div style={{
          background: "rgba(0,230,118,0.07)", border: "1px solid rgba(0,230,118,0.2)",
          borderRadius: 6, padding: "8px 12px", marginBottom: r.source_url ? 10 : 0,
        }}>
          <span style={{ fontSize: 11, fontFamily: "var(--font-mono)", color: "var(--green)", fontWeight: 600 }}>
            ✓ CORRECT FACT:{" "}
          </span>
          <span style={{ fontSize: 13 }}>{r.correct_fact}</span>
        </div>
      )}
      {r.source_url && (
        <a href={r.source_url} target="_blank" rel="noopener noreferrer" style={{
          fontSize: 12, color: "var(--cyan)", fontFamily: "var(--font-mono)", textDecoration: "none",
        }}>
          View Source →
        </a>
      )}
    </div>
  )
}

export default function App() {
  const [file, setFile] = useState(null)
  const [isDragging, setIsDragging] = useState(false)
  const [isScanning, setIsScanning] = useState(false)
  const [scanComplete, setScanComplete] = useState(false)
  const [liveResults, setLiveResults] = useState([])
  const [error, setError] = useState(null)
  const [progress, setProgress] = useState(null)
  const pollRef = useRef(null)
  const inputRef = useRef(null)
  const resultsEndRef = useRef(null)
  const prevResultsLen = useRef(0)
  const knownResultsCount = useRef(0)

  useEffect(() => () => clearTimeout(pollRef.current), [])

  useEffect(() => {
    if (liveResults.length > prevResultsLen.current) {
      resultsEndRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" })
      prevResultsLen.current = liveResults.length
    }
  }, [liveResults.length])

  const pollJob = (jobId) => {
    clearTimeout(pollRef.current)
    knownResultsCount.current = 0

    const scheduleNext = (ms) => {
      pollRef.current = setTimeout(tick, ms)
    }

    const fetchNewResults = async (fromOffset) => {
      const res = await apiFetch(
        `/api/jobs/${jobId}?include_results=true&results_offset=${fromOffset}&results_limit=100`
      )
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || "Poll failed")
      if (data.results?.length) {
        setLiveResults((prev) => [...prev, ...data.results])
      }
      knownResultsCount.current = data.results_total ?? fromOffset
    }

    const tick = async () => {
      try {
        const res = await apiFetch(`/api/jobs/${jobId}?include_results=false`)
        const data = await res.json()
        if (res.status === 404) {
          throw new Error("Job not found — backend may have restarted. Please upload again.")
        }
        if (!res.ok) throw new Error(data.detail || "Poll failed")

        setProgress({
          status: data.status,
          completed: data.completed,
          total: data.total,
          pct: data.progress_pct,
          verified: data.verified,
          inaccurate: data.inaccurate,
          false: data.false,
          currentClaimIndex: data.current_claim_index ?? 0,
          phase: data.phase ?? "",
        })

        const totalResults = data.results_total ?? 0
        if (totalResults > knownResultsCount.current) {
          await fetchNewResults(knownResultsCount.current)
        }

        if (data.status === "completed") {
          if (totalResults > knownResultsCount.current) {
            await fetchNewResults(knownResultsCount.current)
          }
          setIsScanning(false)
          setScanComplete(true)
          return
        }
        if (data.status === "failed") {
          setIsScanning(false)
          setError(data.error || "Job failed.")
          return
        }

        const slow = data.phase === "searching" || data.phase === "verifying"
        scheduleNext(slow ? POLL_MS_SLOW : POLL_MS)
      } catch (e) {
        setIsScanning(false)
        setError(e.message)
      }
    }

    tick()
  }

  const handleDrop = (e) => {
    e.preventDefault()
    setIsDragging(false)
    const dropped = e.dataTransfer.files[0]
    if (dropped?.type === "application/pdf") {
      setFile(dropped)
      setError(null)
    } else {
      setError("Please upload a PDF file.")
    }
  }

  const handleFileChange = (e) => {
    const picked = e.target.files[0]
    if (picked) {
      setFile(picked)
      setError(null)
    }
  }

  const handleSubmit = async () => {
    if (!file) return
    setIsScanning(true)
    setScanComplete(false)
    setError(null)
    setLiveResults([])
    prevResultsLen.current = 0
    knownResultsCount.current = 0
    setProgress({ status: "queued", completed: 0, total: 0, pct: 0, verified: 0, inaccurate: 0, false: 0 })

    const formData = new FormData()
    formData.append("file", file)

    try {
      const res = await apiFetch("/api/jobs", { method: "POST", body: formData })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || "Failed to start job")
      if (!data.job_id) throw new Error("No job_id returned from server")
      pollJob(data.job_id)
    } catch (err) {
      setIsScanning(false)
      setProgress(null)
      setError(err.message)
    }
  }

  const reset = () => {
    clearTimeout(pollRef.current)
    setFile(null)
    setLiveResults([])
    prevResultsLen.current = 0
    setError(null)
    setProgress(null)
    setIsScanning(false)
    setScanComplete(false)
  }

  const fmt = (n) => (n / 1024 / 1024).toFixed(2) + " MB"
  const showUpload = !isScanning && !scanComplete
  const scanningActive = isScanning || scanComplete

  const FLOW_STEPS = [
    { id: "claim", label: "Claim" },
    { id: "searching", label: "Web search" },
    { id: "verifying", label: "AI verify" },
    { id: "result", label: "Result" },
  ]

  const statusLabel = () => {
    if (scanComplete) return "Scan complete"
    if (progress?.status === "extracting") return "Extracting claims from PDF…"
    const n = progress?.currentClaimIndex || progress?.completed + 1
    const total = progress?.total
    if (total > 0 && (progress.completed < total || progress.phase)) {
      const step = FLOW_STEPS.find((s) => s.id === progress.phase)
      if (step) return `Claim ${n} of ${total}: ${step.label}…`
      return `Claim ${n} of ${total}…`
    }
    return "Starting scan…"
  }

  const activeFlowIndex = FLOW_STEPS.findIndex((s) => s.id === progress?.phase)

  return (
    <div style={{ maxWidth: 760, margin: "0 auto", padding: "48px 24px 80px" }}>

      <div style={{ marginBottom: 48 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 12, marginBottom: 8 }}>
          <span style={{ color: "var(--cyan)", fontSize: 28, fontFamily: "var(--font-head)" }}>◈</span>
          <h1 style={{ fontFamily: "var(--font-head)", fontSize: 28, fontWeight: 800, letterSpacing: "-0.5px" }}>
            TruthLens
          </h1>
        </div>
        <p style={{ fontFamily: "var(--font-mono)", fontSize: 12, color: "var(--muted)", letterSpacing: "0.05em" }}>
          LIVE CLAIM-BY-CLAIM FACT VERIFICATION
        </p>
      </div>

      {showUpload && (
        <div
          onDragOver={(e) => { e.preventDefault(); setIsDragging(true) }}
          onDragLeave={() => setIsDragging(false)}
          onDrop={handleDrop}
          onClick={() => !file && inputRef.current?.click()}
          style={{
            border: `2px dashed ${isDragging ? "var(--cyan)" : "rgba(255,255,255,0.15)"}`,
            borderRadius: 12, padding: "52px 24px", textAlign: "center",
            background: isDragging ? "rgba(0,229,255,0.04)" : "var(--surface)",
            cursor: file ? "default" : "pointer", marginBottom: 16,
          }}
        >
          <input ref={inputRef} type="file" accept=".pdf" onChange={handleFileChange} style={{ display: "none" }} />
          {file ? (
            <div>
              <div style={{ fontSize: 36, marginBottom: 12 }}>📄</div>
              <p style={{ fontFamily: "var(--font-mono)", fontSize: 14, color: "var(--cyan)" }}>{file.name}</p>
              <p style={{ fontSize: 12, color: "var(--muted)" }}>{fmt(file.size)}</p>
            </div>
          ) : (
            <div>
              <div style={{ fontSize: 40, marginBottom: 16, opacity: 0.5 }}>⬆</div>
              <p style={{ fontSize: 16, fontWeight: 500 }}>Drop your PDF here</p>
              <p style={{ fontSize: 13, color: "var(--muted)", marginTop: 6 }}>max 10MB</p>
            </div>
          )}
        </div>
      )}

      {scanningActive && file && (
        <div style={{
          fontFamily: "var(--font-mono)", fontSize: 12, color: "var(--muted)",
          marginBottom: 12, display: "flex", alignItems: "center", gap: 8,
        }}>
          <span>📄</span>
          <span style={{ color: "var(--cyan)" }}>{file.name}</span>
        </div>
      )}

      {scanningActive && progress && (
        <div style={{
          background: "var(--surface)",
          border: `1px solid ${scanComplete ? "rgba(0,230,118,0.35)" : "var(--border)"}`,
          borderRadius: 12,
          padding: "20px",
          marginBottom: 20,
          position: "sticky",
          top: 16,
          zIndex: 10,
          boxShadow: scanComplete ? "0 0 20px rgba(0,230,118,0.08)" : "0 8px 32px rgba(0,0,0,0.4)",
        }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 12 }}>
            {isScanning && (
              <span style={{
                width: 14, height: 14, borderRadius: "50%",
                border: "2px solid rgba(255,255,255,0.15)",
                borderTopColor: "var(--cyan)",
                display: "inline-block",
                animation: "spin 0.8s linear infinite",
                flexShrink: 0,
              }} />
            )}
            {scanComplete && (
              <span style={{ color: "var(--green)", fontSize: 16 }}>✓</span>
            )}
            <span style={{
              fontFamily: "var(--font-head)", fontSize: 15, fontWeight: 700,
              color: scanComplete ? "var(--green)" : "var(--text)",
            }}>
              {statusLabel()}
            </span>
          </div>

          {progress.status === "running" && progress.total > 0 && !scanComplete && (
            <div style={{
              display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap",
              marginBottom: 12, fontSize: 11, fontFamily: "var(--font-mono)",
            }}>
              {FLOW_STEPS.map((step, i) => {
                const active = activeFlowIndex === i
                const done = activeFlowIndex > i
                return (
                  <span key={step.id} style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    {i > 0 && <span style={{ color: "var(--border)" }}>→</span>}
                    <span style={{
                      padding: "4px 8px", borderRadius: 6,
                      background: active ? "rgba(0,229,255,0.15)" : done ? "rgba(0,230,118,0.1)" : "var(--surface2)",
                      color: active ? "var(--cyan)" : done ? "var(--green)" : "var(--muted)",
                      border: `1px solid ${active ? "rgba(0,229,255,0.4)" : done ? "rgba(0,230,118,0.3)" : "var(--border)"}`,
                    }}>
                      {done ? "✓ " : ""}{step.label}
                    </span>
                  </span>
                )
              })}
            </div>
          )}

          <div style={{ height: 6, background: "var(--surface2)", borderRadius: 3, overflow: "hidden", marginBottom: 10 }}>
            <div style={{
              height: "100%",
              width: `${scanComplete ? 100 : (progress.pct || (progress.status === "extracting" ? 8 : 2))}%`,
              background: scanComplete ? "var(--green)" : "var(--cyan)",
              transition: "width 0.4s ease, background 0.3s",
            }} />
          </div>

          <div style={{
            display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 8,
            fontSize: 11, fontFamily: "var(--font-mono)", color: "var(--muted)",
          }}>
            <span>{progress.completed} / {progress.total || "…"} claims scanned</span>
            <span>
              <span style={{ color: "var(--green)" }}>✓ {progress.verified}</span>
              {" · "}
              <span style={{ color: "var(--amber)" }}>⚠ {progress.inaccurate}</span>
              {" · "}
              <span style={{ color: "var(--red)" }}>✕ {progress.false}</span>
            </span>
          </div>
        </div>
      )}

      {error && (
        <div style={{
          background: "rgba(255,59,92,0.1)", border: "1px solid rgba(255,59,92,0.3)",
          borderRadius: 8, padding: "12px 16px", marginBottom: 16, color: "var(--red)", fontSize: 14,
        }}>
          {error}
        </div>
      )}

      {liveResults.length > 0 && (
        <div style={{ marginBottom: 24 }}>
          <p style={{
            fontFamily: "var(--font-mono)", fontSize: 11, color: "var(--muted)",
            marginBottom: 14, textTransform: "uppercase", letterSpacing: "0.06em",
          }}>
            Verified claims {isScanning ? "(updating live)" : ""}
          </p>
          <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
            {liveResults.map((r, i) => (
              <ClaimCard
                key={`${r.claim}-${i}`}
                r={r}
                index={i}
                isNew={isScanning && i === liveResults.length - 1}
              />
            ))}
          </div>
          <div ref={resultsEndRef} />
        </div>
      )}

      {showUpload && (
        <button
          onClick={handleSubmit}
          disabled={!file || isScanning}
          style={{
            width: "100%", height: 52, borderRadius: 8,
            background: file && !isScanning ? "var(--cyan)" : "var(--surface2)",
            color: file && !isScanning ? "#0A0A0F" : "var(--muted)",
            border: "none", cursor: file && !isScanning ? "pointer" : "not-allowed",
            fontFamily: "var(--font-head)", fontSize: 15, fontWeight: 700,
          }}
        >
          Analyze Document →
        </button>
      )}

      {scanComplete && (
        <button
          onClick={reset}
          style={{
            width: "100%", marginTop: 8, height: 48, borderRadius: 8,
            background: "none", border: "1px solid var(--border)", color: "var(--muted)",
            cursor: "pointer", fontFamily: "var(--font-body)", fontSize: 14,
          }}
        >
          ← Analyze Another Document
        </button>
      )}

      {isScanning && liveResults.length === 0 && progress?.status === "running" && (
        <p style={{
          textAlign: "center", color: "var(--muted)", fontSize: 13,
          fontFamily: "var(--font-mono)", marginTop: 8, animation: "pulse 1.5s ease-in-out infinite",
        }}>
          First result appearing shortly…
        </p>
      )}
    </div>
  )
}
