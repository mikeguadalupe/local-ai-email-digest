FROM python:3.12-slim

RUN useradd --create-home --uid 1000 --shell /usr/sbin/nologin sorter

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY sorter.py /app/sorter.py

RUN mkdir -p /data /digest && chown sorter:sorter /data /digest /app/sorter.py

USER sorter

ENTRYPOINT ["python", "-u", "/app/sorter.py"]
