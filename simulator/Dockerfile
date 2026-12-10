FROM python:3.12-slim

WORKDIR /app
COPY simut_sim.py /app/simut_sim.py

# Run as an unprivileged user: the simulator needs no root capabilities.
RUN useradd --create-home --uid 10001 simut
USER simut

EXPOSE 18080
ENTRYPOINT ["python3", "/app/simut_sim.py"]
# 0.0.0.0 is required inside the container network namespace; exposure to the host
# is restricted to loopback in docker-compose.yml.
CMD ["--host", "0.0.0.0", "--port", "18080"]
