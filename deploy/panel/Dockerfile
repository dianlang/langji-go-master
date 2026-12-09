FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY deploy/panel/requirements.txt /tmp/vajra-requirements.txt
RUN pip install --no-cache-dir -r /tmp/vajra-requirements.txt
COPY vajra_panel.py vajra_panel.html vajra_jobs.py vajra_wiki_preview.py config.py /app/
COPY module_gbf /app/module_gbf
COPY module_huiji /app/module_huiji
USER 10001:10001
CMD ["python", "/app/vajra_panel.py"]
