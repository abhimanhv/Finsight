import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ActivityIndicator,
  Modal,
  ScrollView,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Radii, Spacing, Typography, useTheme, ThemeColors } from '../theme';
import { authenticatedGet, authenticatedPost, authenticatedRequest } from '../services/auth';

export interface NotificationItem {
  id: string;
  type: string;
  title: string;
  body: string;
  is_read: boolean;
  created_at: string;
}

interface NotificationsResponse {
  notifications: NotificationItem[];
  unread_count: number;
}

interface NotificationsModalProps {
  visible: boolean;
  onClose: () => void;
  onUnreadCountChange?: (count: number) => void;
}

export default function NotificationsModal({
  visible,
  onClose,
  onUnreadCountChange,
}: NotificationsModalProps) {
  const insets = useSafeAreaInsets();
  const { colors, isDark } = useTheme();
  const styles = useMemo(() => getStyles(colors, isDark), [colors, isDark]);

  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [loading, setLoading] = useState(true);

  const fetchNotifications = useCallback(async () => {
    try {
      const data = await authenticatedGet<NotificationsResponse>('/notifications');
      setNotifications(data.notifications);
      setUnreadCount(data.unread_count);
      onUnreadCountChange?.(data.unread_count);
    } catch {
      // Keep silent on background poll failure
    } finally {
      setLoading(false);
    }
  }, [onUnreadCountChange]);

  useEffect(() => {
    if (visible) {
      void fetchNotifications();
    }
  }, [visible, fetchNotifications]);

  const handleMarkRead = async (item: NotificationItem) => {
    if (item.is_read) return;
    try {
      await authenticatedRequest(`/notifications/${item.id}/read`, { method: 'PATCH' });
      setNotifications((prev) =>
        prev.map((n) => (n.id === item.id ? { ...n, is_read: true } : n))
      );
      setUnreadCount((c) => Math.max(0, c - 1));
      onUnreadCountChange?.(Math.max(0, unreadCount - 1));
    } catch {
      // Ignore
    }
  };

  const handleReadAll = async () => {
    try {
      await authenticatedPost('/notifications/read-all', {});
      setNotifications((prev) => prev.map((n) => ({ ...n, is_read: true })));
      setUnreadCount(0);
      onUnreadCountChange?.(0);
    } catch {
      // Ignore
    }
  };

  const getTypeIcon = (type: string) => {
    switch (type) {
      case 'budget_alert':
        return '⚠';
      case 'goal_milestone':
        return '🎯';
      case 'recurring_due':
        return '⏱';
      case 'payment':
        return '💸';
      default:
        return '🔔';
    }
  };

  return (
    <Modal visible={visible} animationType="slide" presentationStyle="pageSheet" onRequestClose={onClose}>
      <View style={[styles.container, { paddingTop: insets.top || 16 }]}>
        {/* Header */}
        <View style={styles.header}>
          <TouchableOpacity style={styles.closeBtn} onPress={onClose} activeOpacity={0.7}>
            <Text style={styles.closeBtnText}>✕ Close</Text>
          </TouchableOpacity>
          <Text style={styles.headerTitle}>Notifications</Text>
          {unreadCount > 0 ? (
            <TouchableOpacity style={styles.readAllBtn} onPress={handleReadAll} activeOpacity={0.7}>
              <Text style={styles.readAllText}>Read All</Text>
            </TouchableOpacity>
          ) : (
            <View style={styles.headerRightSpacer} />
          )}
        </View>

        <ScrollView
          contentContainerStyle={[styles.scrollContent, { paddingBottom: insets.bottom + 24 }]}
          showsVerticalScrollIndicator={false}
        >
          {loading ? (
            <View style={styles.centerBox}>
              <ActivityIndicator size="small" color={colors.primary} />
            </View>
          ) : notifications.length === 0 ? (
            <View style={styles.emptyBox}>
              <Text style={styles.emptyIcon}>🔔</Text>
              <Text style={styles.emptyTitle}>No Notifications</Text>
              <Text style={styles.emptySub}>
                Budget alerts, goal milestones, and payment confirmations will appear here.
              </Text>
            </View>
          ) : (
            notifications.map((item) => (
              <TouchableOpacity
                key={item.id}
                style={[styles.itemCard, !item.is_read && styles.itemCardUnread]}
                onPress={() => void handleMarkRead(item)}
                activeOpacity={0.8}
              >
                <View style={styles.itemHeader}>
                  <View style={styles.itemTypeBadge}>
                    <Text style={styles.itemTypeIcon}>{getTypeIcon(item.type)}</Text>
                    <Text style={styles.itemTypeText}>{item.type.replace('_', ' ').toUpperCase()}</Text>
                  </View>
                  {!item.is_read && <View style={styles.unreadDot} />}
                </View>

                <Text style={styles.itemTitle}>{item.title}</Text>
                <Text style={styles.itemBody}>{item.body}</Text>
                <Text style={styles.itemDate}>
                  {new Date(item.created_at).toLocaleString('en-IN', {
                    day: 'numeric',
                    month: 'short',
                    hour: 'numeric',
                    minute: 'numeric',
                  })}
                </Text>
              </TouchableOpacity>
            ))
          )}
        </ScrollView>
      </View>
    </Modal>
  );
}

const getStyles = (colors: ThemeColors, isDark: boolean) =>
  StyleSheet.create({
    container: {
      flex: 1,
      backgroundColor: colors.background,
    },
    header: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'space-between',
      paddingHorizontal: Spacing.margin,
      paddingVertical: 14,
      borderBottomWidth: 1,
      borderBottomColor: colors.border,
      backgroundColor: colors.surfaceDim,
    },
    closeBtn: {
      backgroundColor: colors.surfaceContainerHigh,
      paddingHorizontal: 10,
      paddingVertical: 5,
      borderRadius: Radii.full,
    },
    closeBtnText: {
      ...Typography.labelSm,
      color: colors.primary,
      fontWeight: '700',
    },
    headerTitle: {
      ...Typography.headlineSm,
      color: colors.textPrimary,
      fontWeight: '700',
    },
    readAllBtn: {
      paddingHorizontal: 8,
      paddingVertical: 4,
    },
    readAllText: {
      ...Typography.labelSm,
      color: colors.primary,
      fontWeight: '600',
    },
    headerRightSpacer: {
      width: 50,
    },
    scrollContent: {
      padding: Spacing.margin,
      gap: 10,
    },
    centerBox: {
      padding: 40,
      alignItems: 'center',
    },
    emptyBox: {
      alignItems: 'center',
      paddingVertical: 60,
      gap: 8,
    },
    emptyIcon: {
      fontSize: 36,
      marginBottom: 8,
    },
    emptyTitle: {
      ...Typography.headlineSm,
      color: colors.textPrimary,
      fontWeight: '600',
    },
    emptySub: {
      ...Typography.bodySm,
      color: colors.textSecondary,
      textAlign: 'center',
      maxWidth: 260,
    },
    itemCard: {
      backgroundColor: colors.card,
      borderRadius: Radii.lg,
      padding: Spacing.md,
      borderWidth: 1,
      borderColor: colors.cardBorder,
      gap: 4,
    },
    itemCardUnread: {
      borderColor: colors.primary,
      backgroundColor: colors.surfaceContainer,
    },
    itemHeader: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
      marginBottom: 4,
    },
    itemTypeBadge: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 6,
    },
    itemTypeIcon: {
      fontSize: 14,
    },
    itemTypeText: {
      ...Typography.labelCaps,
      color: colors.textSecondary,
      fontWeight: '700',
    },
    unreadDot: {
      width: 8,
      height: 8,
      borderRadius: 4,
      backgroundColor: colors.primary,
    },
    itemTitle: {
      ...Typography.labelMd,
      color: colors.textPrimary,
      fontWeight: '700',
    },
    itemBody: {
      ...Typography.bodySm,
      color: colors.textSecondary,
      lineHeight: 18,
    },
    itemDate: {
      ...Typography.labelCaps,
      color: colors.textMuted,
      marginTop: 4,
    },
  });
