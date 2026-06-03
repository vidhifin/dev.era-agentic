"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Activity,
  Eye,
  EyeOff,
  ArrowRight,
  Mail,
  Lock,
  User,
  Check,
  Zap,
  Shield,
  BarChart3,
} from "lucide-react";

const features = [
  {
    icon: BarChart3,
    title: "Advanced Analytics",
    description: "Professional-grade charts and technical indicators",
  },
  {
    icon: Zap,
    title: "AI-Powered Insights",
    description: "Get intelligent recommendations from our AI engine",
  },
  {
    icon: Shield,
    title: "Secure & Reliable",
    description: "Bank-grade security with 99.9% uptime guarantee",
  },
];

const plans = [
  { name: "Free", price: "₹0", features: ["5 AI queries/day", "Basic charts", "Limited stocks"] },
  { name: "Pro", price: "₹999", features: ["Unlimited AI queries", "Real-time alerts", "All 5000+ stocks"], popular: true },
];

export default function SignupPage() {
  const router = useRouter();
  const [showPassword, setShowPassword] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [step, setStep] = useState(1);
  const [selectedPlan, setSelectedPlan] = useState("Free");
  const [formData, setFormData] = useState({
    name: "",
    email: "",
    password: "",
    agreeTerms: false,
  });

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (step === 1) {
      setStep(2);
      return;
    }
    setIsLoading(true);
    
    try {
      const response = await fetch("/api/auth/register", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          name: formData.name,
          email: formData.email,
          password: formData.password,
        }),
      });
      
      const data = await response.json();
      
      if (!response.ok) {
        throw new Error(data.error || "Registration failed");
      }
      
      // Store token locally
      localStorage.setItem("token", data.token);
      localStorage.setItem("user", JSON.stringify(data.user));
      
      router.push("/");
    } catch (error: any) {
      alert(error.message);
    } finally {
      setIsLoading(false);
    }
  };

  const passwordStrength = (password: string) => {
    let strength = 0;
    if (password.length >= 8) strength++;
    if (/[A-Z]/.test(password)) strength++;
    if (/[0-9]/.test(password)) strength++;
    if (/[^A-Za-z0-9]/.test(password)) strength++;
    return strength;
  };

  const strength = passwordStrength(formData.password);

  return (
    <div className="min-h-screen bg-background flex flex-col md:flex-row">
      {/* Left Panel - Form */}
      <div className="flex-1 flex items-center justify-center p-4 sm:p-6 lg:p-12 min-h-screen md:min-h-0">
        <div className="w-full max-w-md space-y-6 sm:space-y-8">
          {/* Logo */}
          <div className="flex items-center gap-3">
            <div className="relative">
              <div className="absolute inset-0 bg-accent/30 blur-lg rounded-lg" />
              <div className="relative h-10 w-10 rounded-lg bg-gradient-to-br from-accent to-accent/70 flex items-center justify-center">
                <Activity className="h-5 w-5 text-accent-foreground" />
              </div>
            </div>
            <span className="text-xl font-bold tracking-tight">ERA AI</span>
          </div>

          {/* Progress Steps */}
          <div className="flex items-center gap-2">
            <div className={cn(
              "h-2 flex-1 rounded-full transition-colors",
              step >= 1 ? "bg-accent" : "bg-secondary"
            )} />
            <div className={cn(
              "h-2 flex-1 rounded-full transition-colors",
              step >= 2 ? "bg-accent" : "bg-secondary"
            )} />
          </div>

          {/* Header */}
          <div>
            <h2 className="text-xl sm:text-2xl font-bold">
              {step === 1 ? "Create your account" : "Choose your plan"}
            </h2>
            <p className="text-muted-foreground mt-2">
              {step === 1
                ? "Start your journey to smarter investing"
                : "Select the plan that works best for you"}
            </p>
          </div>

          {step === 1 ? (
            /* Step 1: Account Details */
            <form onSubmit={handleSubmit} className="space-y-4 sm:space-y-6">
              <div className="space-y-4">
                <div className="space-y-2">
                  <Label htmlFor="name">Full Name</Label>
                  <div className="relative">
                    <User className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
                    <Input
                      id="name"
                      type="text"
                      placeholder="John Doe"
                      value={formData.name}
                      onChange={(e) =>
                        setFormData({ ...formData, name: e.target.value })
                      }
                      className="pl-10 h-11 sm:h-12 bg-secondary/50 border-border/50 focus:border-accent text-base"
                      required
                    />
                  </div>
                </div>

                <div className="space-y-2">
                  <Label htmlFor="email">Email</Label>
                  <div className="relative">
                    <Mail className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
                    <Input
                      id="email"
                      type="email"
                      placeholder="name@example.com"
                      value={formData.email}
                      onChange={(e) =>
                        setFormData({ ...formData, email: e.target.value })
                      }
                      className="pl-10 h-11 sm:h-12 bg-secondary/50 border-border/50 focus:border-accent text-base"
                      required
                    />
                  </div>
                </div>

                <div className="space-y-2">
                  <Label htmlFor="password">Password</Label>
                  <div className="relative">
                    <Lock className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
                    <Input
                      id="password"
                      type={showPassword ? "text" : "password"}
                      placeholder="Create a strong password"
                      value={formData.password}
                      onChange={(e) =>
                        setFormData({ ...formData, password: e.target.value })
                      }
                      className="pl-10 pr-10 h-11 sm:h-12 bg-secondary/50 border-border/50 focus:border-accent text-base"
                      required
                    />
                    <button
                      type="button"
                      onClick={() => setShowPassword(!showPassword)}
                      className="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground transition-colors"
                    >
                      {showPassword ? (
                        <EyeOff className="h-4 w-4" />
                      ) : (
                        <Eye className="h-4 w-4" />
                      )}
                    </button>
                  </div>
                  {/* Password Strength */}
                  {formData.password && (
                    <div className="space-y-2">
                      <div className="flex gap-1">
                        {[1, 2, 3, 4].map((level) => (
                          <div
                            key={level}
                            className={cn(
                              "h-1 flex-1 rounded-full transition-colors",
                              strength >= level
                                ? strength <= 2
                                  ? "bg-chart-loss"
                                  : strength === 3
                                  ? "bg-amber-500"
                                  : "bg-chart-profit"
                                : "bg-secondary"
                            )}
                          />
                        ))}
                      </div>
                      <p className="text-xs text-muted-foreground">
                        {strength <= 2
                          ? "Weak password"
                          : strength === 3
                          ? "Good password"
                          : "Strong password"}
                      </p>
                    </div>
                  )}
                </div>
              </div>

              <div className="flex items-start gap-2">
                <Checkbox
                  id="terms"
                  checked={formData.agreeTerms}
                  onCheckedChange={(checked) =>
                    setFormData({ ...formData, agreeTerms: checked as boolean })
                  }
                />
                <Label htmlFor="terms" className="text-sm font-normal cursor-pointer leading-tight">
                  I agree to the{" "}
                  <Link href="/terms" className="text-accent hover:underline">
                    Terms of Service
                  </Link>{" "}
                  and{" "}
                  <Link href="/privacy" className="text-accent hover:underline">
                    Privacy Policy
                  </Link>
                </Label>
              </div>

              <Button
                type="submit"
                disabled={!formData.agreeTerms}
                className={cn(
                  "w-full h-11 sm:h-12 bg-accent hover:bg-accent/90 text-accent-foreground font-semibold text-base",
                  "transition-all duration-300"
                )}
              >
                <div className="flex items-center gap-2">
                  Continue
                  <ArrowRight className="h-4 w-4" />
                </div>
              </Button>
            </form>
          ) : (
            /* Step 2: Plan Selection */
            <form onSubmit={handleSubmit} className="space-y-4 sm:space-y-6">
              <div className="space-y-3 sm:space-y-4">
                {plans.map((plan) => (
                  <button
                    key={plan.name}
                    type="button"
                    onClick={() => setSelectedPlan(plan.name)}
                    className={cn(
                      "w-full p-3 sm:p-4 rounded-xl border text-left transition-all",
                      selectedPlan === plan.name
                        ? "border-accent bg-accent/10"
                        : "border-border/50 bg-secondary/30 hover:border-border"
                    )}
                  >
                    <div className="flex items-start justify-between">
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="font-semibold">{plan.name}</span>
                          {plan.popular && (
                            <span className="px-2 py-0.5 text-[10px] font-medium bg-accent text-accent-foreground rounded-full">
                              POPULAR
                            </span>
                          )}
                        </div>
                        <p className="text-xl sm:text-2xl font-bold mt-1">
                          {plan.price}
                          <span className="text-sm font-normal text-muted-foreground">
                            /month
                          </span>
                        </p>
                      </div>
                      <div
                        className={cn(
                          "h-5 w-5 rounded-full border-2 flex items-center justify-center transition-colors",
                          selectedPlan === plan.name
                            ? "border-accent bg-accent"
                            : "border-muted-foreground"
                        )}
                      >
                        {selectedPlan === plan.name && (
                          <Check className="h-3 w-3 text-accent-foreground" />
                        )}
                      </div>
                    </div>
                    <ul className="mt-3 space-y-1">
                      {plan.features.map((feature) => (
                        <li
                          key={feature}
                          className="text-sm text-muted-foreground flex items-center gap-2"
                        >
                          <Check className="h-3 w-3 text-chart-profit" />
                          {feature}
                        </li>
                      ))}
                    </ul>
                  </button>
                ))}
              </div>

              <div className="flex gap-2 sm:gap-3">
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => setStep(1)}
                  className="flex-1 h-11 sm:h-12 bg-secondary/30 border-border/50"
                >
                  Back
                </Button>
                <Button
                  type="submit"
                  disabled={isLoading}
                  className={cn(
                    "flex-1 h-11 sm:h-12 bg-accent hover:bg-accent/90 text-accent-foreground font-semibold text-base",
                    "transition-all duration-300",
                    isLoading && "opacity-70"
                  )}
                >
                  {isLoading ? (
                    <div className="flex items-center gap-2">
                      <div className="h-4 w-4 border-2 border-accent-foreground/30 border-t-accent-foreground rounded-full animate-spin" />
                      Creating account...
                    </div>
                  ) : (
                    <div className="flex items-center gap-2">
                      Create Account
                      <ArrowRight className="h-4 w-4" />
                    </div>
                  )}
                </Button>
              </div>
            </form>
          )}

          {/* Divider */}
          <div className="relative">
            <div className="absolute inset-0 flex items-center">
              <div className="w-full border-t border-border/50" />
            </div>
            <div className="relative flex justify-center text-xs">
              <span className="bg-background px-4 text-muted-foreground">
                Or continue with
              </span>
            </div>
          </div>

          {/* Social Login */}
          <div className="grid grid-cols-2 gap-3 sm:gap-4">
            <Button
              type="button"
              variant="outline"
              className="h-11 sm:h-12 bg-secondary/30 border-border/50 hover:bg-secondary/50 hover:border-accent/30 text-sm sm:text-base"
            >
              <svg className="h-4 w-4 sm:h-5 sm:w-5 mr-2" viewBox="0 0 24 24">
                <path
                  fill="currentColor"
                  d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"
                />
                <path
                  fill="currentColor"
                  d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
                />
                <path
                  fill="currentColor"
                  d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z"
                />
                <path
                  fill="currentColor"
                  d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z"
                />
              </svg>
              Google
            </Button>
            <Button
              type="button"
              variant="outline"
              className="h-11 sm:h-12 bg-secondary/30 border-border/50 hover:bg-secondary/50 hover:border-accent/30 text-sm sm:text-base"
            >
              <svg className="h-4 w-4 sm:h-5 sm:w-5 mr-2" fill="currentColor" viewBox="0 0 24 24">
                <path d="M12 0c-6.626 0-12 5.373-12 12 0 5.302 3.438 9.8 8.207 11.387.599.111.793-.261.793-.577v-2.234c-3.338.726-4.033-1.416-4.033-1.416-.546-1.387-1.333-1.756-1.333-1.756-1.089-.745.083-.729.083-.729 1.205.084 1.839 1.237 1.839 1.237 1.07 1.834 2.807 1.304 3.492.997.107-.775.418-1.305.762-1.604-2.665-.305-5.467-1.334-5.467-5.931 0-1.311.469-2.381 1.236-3.221-.124-.303-.535-1.524.117-3.176 0 0 1.008-.322 3.301 1.23.957-.266 1.983-.399 3.003-.404 1.02.005 2.047.138 3.006.404 2.291-1.552 3.297-1.23 3.297-1.23.653 1.653.242 2.874.118 3.176.77.84 1.235 1.911 1.235 3.221 0 4.609-2.807 5.624-5.479 5.921.43.372.823 1.102.823 2.222v3.293c0 .319.192.694.801.576 4.765-1.589 8.199-6.086 8.199-11.386 0-6.627-5.373-12-12-12z" />
              </svg>
              GitHub
            </Button>
          </div>

          {/* Login Link */}
          <p className="text-center text-sm text-muted-foreground">
            Already have an account?{" "}
            <Link
              href="/login"
              className="text-accent hover:text-accent/80 font-medium transition-colors"
            >
              Sign in
            </Link>
          </p>
        </div>
      </div>

      {/* Right Panel - Features */}
      <div className="hidden md:flex md:w-2/5 lg:w-1/2 relative overflow-hidden">
        {/* Gradient Background */}
        <div className="absolute inset-0 bg-gradient-to-bl from-accent/20 via-background to-background" />

        {/* Grid Pattern */}
        <div
          className="absolute inset-0 opacity-[0.03]"
          style={{
            backgroundImage: `linear-gradient(var(--border) 1px, transparent 1px),
                             linear-gradient(90deg, var(--border) 1px, transparent 1px)`,
            backgroundSize: "60px 60px",
          }}
        />

        {/* Floating Elements */}
        <div className="absolute top-32 right-20 w-72 h-72 bg-accent/10 rounded-full blur-3xl animate-pulse" />
        <div className="absolute bottom-20 left-20 w-96 h-96 bg-chart-profit/10 rounded-full blur-3xl animate-pulse" style={{ animationDelay: "1s" }} />

        {/* Content */}
        <div className="relative z-10 flex flex-col justify-center p-8 lg:p-12 w-full">
          <div className="max-w-md ml-auto space-y-6 lg:space-y-8">
            <div className="space-y-3 lg:space-y-4">
              <h2 className="text-2xl lg:text-3xl font-bold text-balance">
                Everything you need to
                <br />
                <span className="text-accent">invest smarter</span>
              </h2>
              <p className="text-muted-foreground text-pretty">
                Join thousands of investors who trust ERA AI for their
                market analysis and investment decisions.
              </p>
            </div>

            {/* Features */}
            <div className="space-y-3 lg:space-y-4">
              {features.map((feature) => (
                <div
                  key={feature.title}
                  className="glass-card p-3 lg:p-4 flex items-start gap-3 lg:gap-4"
                >
                  <div className="h-8 w-8 lg:h-10 lg:w-10 rounded-lg bg-accent/20 flex items-center justify-center shrink-0">
                    <feature.icon className="h-4 w-4 lg:h-5 lg:w-5 text-accent" />
                  </div>
                  <div>
                    <h3 className="font-semibold">{feature.title}</h3>
                    <p className="text-sm text-muted-foreground">
                      {feature.description}
                    </p>
                  </div>
                </div>
              ))}
            </div>

            {/* Trust Badges - Hidden on tablets for space */}
            <div className="pt-4 border-t border-border/30 hidden lg:block">
              <p className="text-xs text-muted-foreground mb-3">
                Trusted by investors from
              </p>
              <div className="flex items-center gap-6 opacity-50">
                <span className="text-sm font-semibold">HDFC</span>
                <span className="text-sm font-semibold">ICICI</span>
                <span className="text-sm font-semibold">Zerodha</span>
                <span className="text-sm font-semibold">Groww</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
