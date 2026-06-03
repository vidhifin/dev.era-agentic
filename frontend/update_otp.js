const fs = require('fs');
const path = require('path');

const filePath = path.join(__dirname, 'app', 'signup', 'page.tsx');
let content = fs.readFileSync(filePath, 'utf8');

// 1. Add `otp` state
content = content.replace(
  'const [focused, setFocused] = useState<string | null>(null);',
  'const [focused, setFocused] = useState<string | null>(null);\n  const [otp, setOtp] = useState("");'
);

// 2. Update `handleSubmit`
const newHandleSubmit = `const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (step === 1) { setStep(2); return; }
    
    setLoading(true);
    try {
      if (step === 2) {
        const { data, error } = await supabase.auth.signUp({
          email: form.email, password: form.password,
          options: { data: { full_name: form.name, plan, access_expires_at: new Date(Date.now() + 24 * 60 * 60 * 1000).toISOString() } },
        });
        if (error) throw error;
        if (data.session) {
          localStorage.setItem("token", data.session.access_token);
          localStorage.setItem("user", JSON.stringify(data.user));
          router.push("/dashboard");
        } else {
          setStep(3);
        }
      } else if (step === 3) {
        const { data, error } = await supabase.auth.verifyOtp({
          email: form.email,
          token: otp,
          type: 'signup'
        });
        if (error) throw error;
        if (data.session) {
          localStorage.setItem("token", data.session.access_token);
          localStorage.setItem("user", JSON.stringify(data.user));
          router.push("/dashboard");
        } else {
          alert("Could not verify session.");
        }
      }
    } catch (err: any) { alert(err.message); }
    finally { setLoading(false); }
  };`;

content = content.replace(/const handleSubmit = async.*?finally \{ setLoading\(false\); \}\n  };/s, newHandleSubmit);

// 3. Step indicator
content = content.replace(
  '{[1, 2].map((n) => (',
  '{[1, 2, 3].map((n) => ('
);

// 4. Progress bar
content = content.replace(
  'width: step === 1 ? "50%" : "100%",',
  'width: step === 1 ? "33%" : step === 2 ? "66%" : "100%",'
);

// 5. Headers
content = content.replace(
  '{step === 1 ? "Step 1 of 2 — Your Details" : "Step 2 of 2 — Your Plan"}',
  '{step === 1 ? "Step 1 of 3 — Your Details" : step === 2 ? "Step 2 of 3 — Your Plan" : "Step 3 of 3 — Verify"}'
);
content = content.replace(
  '{step === 1 ? "Create your account." : "Choose your tier."}',
  '{step === 1 ? "Create your account." : step === 2 ? "Choose your tier." : "Verify your email."}'
);
content = content.replace(
  '{step === 1 ? "Join 50,000+ investors using ERA AI." : "You can upgrade or downgrade anytime."}',
  '{step === 1 ? "Join 50,000+ investors using ERA AI." : step === 2 ? "You can upgrade or downgrade anytime." : "Enter the 6-digit code sent to your email."}'
);

// Fallback for the above line if "using ERA AI." isn't exactly matching (since we renamed ERA -> ERA AI)
// The renaming script already ran, so it should be "ERA AI."
content = content.replace(
  '{step === 1 ? "Join 50,000+ investors using ERA." : "You can upgrade or downgrade anytime."}',
  '{step === 1 ? "Join 50,000+ investors using ERA AI." : step === 2 ? "You can upgrade or downgrade anytime." : "Enter the 6-digit code sent to your email."}'
);


// 6. Step 3 Form UI
// The current code has `) : (` which leads to STEP 2. We change it to `) : step === 2 ? (`
content = content.replace(
  ') : (\n                  /* ────── STEP 2 ────── */',
  ') : step === 2 ? (\n                  /* ────── STEP 2 ────── */'
);

// Find the end of step 2 form. It ends with: `</form>` right before the `</div>` closing `step-content`.
// We will replace `</form>\n                </div>\n              </div>` with the step 3 block.
const step3Code = `</form>
                ) : (
                  /* ────── STEP 3 ────── */
                  <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: "14px" }}>
                    <div>
                      <label style={{ display: "block", fontFamily: "'DM Mono', monospace", fontSize: "10px", color: "#a1a1aa", letterSpacing: "0.2em", textTransform: "uppercase", marginBottom: "8px" }}>One-Time Password</label>
                      <div style={{ position: "relative" }}>
                        <svg style={{ position: "absolute", left: "14px", top: "50%", transform: "translateY(-50%)", opacity: 0.3 }} width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="oklch(0.72 0.19 160)" strokeWidth="1.5">
                          <rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>
                        </svg>
                        <input type="text" placeholder="123456" value={otp}
                          onChange={(e) => setOtp(e.target.value)}
                          onFocus={() => setFocused("otp")} onBlur={() => setFocused(null)}
                          style={{...inputStyle("otp"), letterSpacing: "0.5em", textAlign: "center"}} required maxLength={6} />
                      </div>
                    </div>
                    <button type="submit" className="submit-btn" disabled={loading || otp.length < 6} style={{ marginTop: "6px" }}>
                      <span style={{ display: "flex", alignItems: "center", justifyContent: "center", gap: "10px" }}>
                        {loading ? "Verifying..." : "Verify & Access Dashboard"}
                        {!loading && <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5"><line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/></svg>}
                      </span>
                    </button>
                  </form>
                )}
              </div>
            </div>`;

content = content.replace(/<\/form>\n                \)\}\n              <\/div>\n            <\/div>/s, step3Code);

fs.writeFileSync(filePath, content);
console.log("Updated signup page with OTP verification.");
