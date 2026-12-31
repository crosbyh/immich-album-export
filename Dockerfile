FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY export_album.py export_directory.py restore_album.py app.py ./

EXPOSE 5000

CMD ["python", "app.py"]
