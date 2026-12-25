FROM python:3.12-slim
WORKDIR /trainer
RUN pip install --no-cache-dir pip==26.3.1 \
    && pip install --no-cache-dir --retries 3 --timeout 90 torch==2.13.0+cpu --index-url https://download.pytorch.org/whl/cpu \
    && pip install --no-cache-dir pillow==13.0.0 numpy==2.4.4 \
    && pip check
RUN pip install --no-cache-dir setuptools==84.2.1 && pip check
RUN useradd --uid 1001 --gid 0 --create-home --shell /usr/sbin/nologin visionlab \
    && mkdir /vision-jobs && chown visionlab:0 /vision-jobs
ENV HOME=/home/visionlab
COPY monitor.py dispatch.py check_dispatch.py jobs.py spatial.py worker.py check_training.py ./
USER visionlab:0
RUN python -c "import getpass, os, pwd; assert os.getuid() == 1001 and pwd.getpwuid(os.getuid()).pw_name == getpass.getuser() == 'visionlab' and os.access('/vision-jobs', os.W_OK)"
RUN python check_dispatch.py -v
RUN python check_training.py -v
CMD ["python", "-u", "worker.py"]
