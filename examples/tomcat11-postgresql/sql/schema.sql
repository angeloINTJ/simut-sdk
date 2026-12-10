-- Esquema do exemplo examples/tomcat11-postgresql. As três primeiras tabelas são as do docs/MANUAL.md, §5,
-- sem nenhuma mudança (um teste confere que o texto é o mesmo).

CREATE TABLE simut_devices (
    uid               VARCHAR(32) PRIMARY KEY,
    host              VARCHAR(255) NOT NULL,
    port              INTEGER NOT NULL DEFAULT 80,
    use_https         BOOLEAN NOT NULL DEFAULT FALSE,
    cfg_crc           CHAR(8),          -- CRC-32 vindo de X-SIMUT-Cfg / status.cfgCrc()
    firmware_version  VARCHAR(32),
    last_sync_at      TIMESTAMPTZ
);

CREATE TABLE simut_sensors (
    device_uid        VARCHAR(32) NOT NULL REFERENCES simut_devices(uid) ON DELETE CASCADE,
    slot              INTEGER NOT NULL,
    active            BOOLEAN NOT NULL,
    type_code         INTEGER NOT NULL,
    type_name         VARCHAR(32) NOT NULL,
    hw_id             VARCHAR(64) NOT NULL,  -- chave estável para séries históricas!
    rom               VARCHAR(32),
    friendly_name     VARCHAR(64) NOT NULL,
    alarms_active     BOOLEAN NOT NULL DEFAULT TRUE,
    maint_rem_sec     INTEGER NOT NULL DEFAULT 0,
    limits_json       JSONB NOT NULL,        -- temp/hum/press/lux min e max
    PRIMARY KEY (device_uid, slot)
);

CREATE TABLE simut_users (
    device_uid        VARCHAR(32) NOT NULL REFERENCES simut_devices(uid) ON DELETE CASCADE,
    simut_user_id     INTEGER NOT NULL,
    username          VARCHAR(64) NOT NULL,
    perms_mask        INTEGER NOT NULL,
    has_pin           BOOLEAN,               -- NULL em firmwares sem display (alpha/air)
    PRIMARY KEY (device_uid, simut_user_id)
);

-- As duas tabelas abaixo não estão no MANUAL: são as que o exemplo usa para guardar o que o aparelho envia.

-- Leituras da telemetria, uma linha por canal de cada registro. O aparelho reenvia o lote que não viu confirmado;
-- a chave primária faz o reenvio não duplicar nada (o exemplo grava com ON CONFLICT DO NOTHING).
CREATE TABLE simut_readings (
    device_uid        VARCHAR(32) NOT NULL REFERENCES simut_devices(uid) ON DELETE CASCADE,
    ts                TIMESTAMPTZ NOT NULL,      -- "ts" do registro (epoch do aparelho)
    channel           VARCHAR(80) NOT NULL,      -- prefixo (t, u, p, l) + hwId do sensor, ou + slot sem hwId
    value             DOUBLE PRECISION NOT NULL,
    received_at       TIMESTAMPTZ NOT NULL DEFAULT now(),  -- quando chegou: o que veio de onde, numa auditoria
    PRIMARY KEY (device_uid, ts, channel)
);

-- Eventos da 2ª linha (alarmes, falhas e manutenção). seq recomeça a cada boot; com ts e o canal, um reenvio do
-- mesmo evento não entra duas vezes.
CREATE TABLE simut_alarm_events (
    device_uid        VARCHAR(32) NOT NULL REFERENCES simut_devices(uid) ON DELETE CASCADE,
    ts                TIMESTAMPTZ NOT NULL,
    seq               INTEGER NOT NULL,
    channel_id        VARCHAR(80) NOT NULL,      -- "id" do evento: prefixo + hwId (ex.: tSTM0001)
    code              VARCHAR(16) NOT NULL,      -- alarm, alarm_sil, alarm_off, alarm_on, alarm_lim, err, ..., maint_on, maint_off
    val               DOUBLE PRECISION,
    lo                DOUBLE PRECISION,
    hi                DOUBLE PRECISION,
    until_ts          TIMESTAMPTZ,               -- fim previsto da manutenção (maint_on)
    username          VARCHAR(64),               -- quem causou o evento; vazio quando foi o aparelho
    raw               JSONB NOT NULL,            -- o objeto como chegou, campos novos do firmware incluídos
    received_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (device_uid, ts, seq, channel_id)
);
