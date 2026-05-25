Create ansible script for the following tasks in direcroty /home/qa/hetzner/drug.rs:
1. Before creating anything or changing configurations save backups and check if it is exists already or ask for confirmation to overwrite with backup
2. Install ollama and quantized model Mistral 7B Q4_K_M on the server and Expose it securely only for local use
3. Configure domain drug.rs in already installed nginx: Flutter web app. 
4. Create example flutter web app running on free custom port of the website drug.rs and connected to quantized model Mistral 7B Q4_K_M. Use ## Flutter app project targets from file ai-project-recommendations.md
5. Make sure the security essentials are met. They are in the file ai-project-recommendations.md
6. Add a simple bearer token thin FastAPI middleware
7. After each step check if it is working as expected.