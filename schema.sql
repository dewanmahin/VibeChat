-- VibeChat MySQL Database Schema
-- Import via phpMyAdmin or let main_server.py auto-create/migrate it on startup.

CREATE DATABASE IF NOT EXISTS chat_app_db
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;

USE chat_app_db;

CREATE TABLE IF NOT EXISTS users (
    id INT AUTO_INCREMENT PRIMARY KEY,
    username VARCHAR(64) UNIQUE NOT NULL,
    password VARCHAR(255) NOT NULL,
    is_admin TINYINT(1) NOT NULL DEFAULT 0,
    public_key TEXT DEFAULT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS banned_users (
    id INT AUTO_INCREMENT PRIMARY KEY,
    username VARCHAR(64) UNIQUE NOT NULL,
    banned_by VARCHAR(64) NOT NULL,
    reason VARCHAR(255) NOT NULL DEFAULT 'No reason provided',
    banned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS messages (
    id INT AUTO_INCREMENT PRIMARY KEY,
    chat_type VARCHAR(16) NOT NULL,
    room_name VARCHAR(64) DEFAULT NULL,
    sender VARCHAR(64) NOT NULL,
    recipient VARCHAR(64) DEFAULT NULL,
    content TEXT NOT NULL,
    attachment_name VARCHAR(255) DEFAULT NULL,
    attachment_size INT DEFAULT NULL,
    is_encrypted TINYINT(1) NOT NULL DEFAULT 0,
    reply_to_id INT DEFAULT NULL,
    reply_sender VARCHAR(64) DEFAULT NULL,
    reply_preview VARCHAR(200) DEFAULT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'sent',
    sent_time VARCHAR(16) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_chat_lookup (chat_type, room_name, sender, recipient)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS message_reactions (
    id INT AUTO_INCREMENT PRIMARY KEY,
    message_id INT NOT NULL,
    username VARCHAR(64) NOT NULL,
    emoji VARCHAR(16) NOT NULL,
    UNIQUE KEY uniq_reaction (message_id, username, emoji),
    INDEX idx_msg_react (message_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
