# Autonomous SEO Blog Generator

This is a standalone version of the ERA SEO Blog Generator. You can use it to automatically generate high-quality, SEO-optimized blog posts for any website.

## Setup Instructions

1. **Install Dependencies**
   Run the following command to install required packages:
   ```bash
   pip install -r requirements.txt
   ```

2. **Configure Environment Variables**
   Rename `.env.example` to `.env` and fill in your API keys:
   - `OPENAI_API_KEY` or `GEMINI_API_KEY` (or both)
   - `PUBLISH_API_URL` (optional, the endpoint to POST the generated blog)
   - `ADMIN_API_KEY` (optional, the key for your backend API)
   - `SAVE_TO_FILE` (defaults to `true`, will save a `.md` copy in the `output/` folder)

3. **Customize Your Website Persona**
   Open `config.json` and change the details to match your new website:
   - `site_name` and `site_description`
   - `target_audience`
   - `content_angle`
   - `trend_queries` (What topics should the agent search for to find viral ideas?)

## How to Run

You can run the script via the batch file:

**To auto-generate a trending topic and write the blog:**
```bash
run_blog.bat
```

**To generate a blog on a specific topic:**
```bash
run_blog.bat "Your specific topic here"
```

The output will be saved locally in the `output/` folder (with markdown frontmatter) and also pushed to your configured `PUBLISH_API_URL` if it is set in your `.env`.
