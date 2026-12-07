-- 酒店卡口聊天室：MySQL 权威持久层建库建表脚本
-- 可直接执行：mysql -u root -p < sql/schema.sql
-- 约束说明见 docs/architecture.md 的“核心表”一节

CREATE DATABASE IF NOT EXISTS chatroom
  DEFAULT CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;

USE chatroom;

-- 1. 账号表：昵称唯一约束是昵称归属的最终裁决
CREATE TABLE IF NOT EXISTS accounts (
  nickname      VARCHAR(32)  NOT NULL COMMENT '昵称，同时作为登录身份',
  created_at    DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '首次登录时间',
  last_login_at DATETIME(3)  NULL COMMENT '最近登录时间',
  status        TINYINT      NOT NULL DEFAULT 1 COMMENT '1=正常 0=禁用',
  PRIMARY KEY (nickname),
  KEY idx_accounts_last_login (last_login_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
  COMMENT='账号（冷区，权威持久层）';

-- 2. 消息表：幂等归档 + 历史游标分页
CREATE TABLE IF NOT EXISTS messages (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  idempotency_key CHAR(32)        NOT NULL COMMENT '幂等键，与 Redis 消息体共用同一值',
  nickname        VARCHAR(32)     NOT NULL COMMENT '冗余昵称，读历史不需要关联账号表',
  content         VARCHAR(500)    NOT NULL,
  seq             BIGINT UNSIGNED NOT NULL COMMENT '全局递增序号，游标分页依据',
  sent_at         DATETIME(3)     NOT NULL COMMENT '应用侧发送时间',
  archived_at     DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '落库时间，用于统计归档时延',
  PRIMARY KEY (id),
  UNIQUE KEY uk_messages_idem (idempotency_key),
  UNIQUE KEY uk_messages_seq (seq),
  KEY idx_messages_sent_at (sent_at),
  KEY idx_messages_nick_seq (nickname, seq)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
  COMMENT='历史消息（冷区，权威持久层）';

-- 3. 审计表：登录/登出留痕
CREATE TABLE IF NOT EXISTS audit_logs (
  id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  nickname   VARCHAR(32)     NOT NULL,
  action     VARCHAR(16)     NOT NULL COMMENT 'login / logout',
  ip         VARCHAR(45)     NOT NULL DEFAULT '' COMMENT '来源 IP，兼容 IPv6',
  created_at DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (id),
  KEY idx_audit_nick_time (nickname, created_at),
  CONSTRAINT ck_audit_action CHECK (action IN ('login', 'logout'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
  COMMENT='登录审计（冷区）';
