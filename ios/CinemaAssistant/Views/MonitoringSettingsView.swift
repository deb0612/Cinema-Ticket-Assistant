import SwiftUI

struct MonitoringSettingsView: View {

    @Binding var settings: MonitoringSettings

    let ticketCount: Int
    let seatPreference: String

    var body: some View {

        Form {

            Section("基本設定") {

                Toggle(
                    "啟用定期刷票",
                    isOn: $settings.enabled
                )

                Picker(
                    "刷票間隔",
                    selection: $settings.intervalSeconds
                ) {
                    ForEach(
                        MonitoringSettings.allowedIntervals,
                        id: \.self
                    ) { seconds in

                        Text("\(seconds / 60) 分鐘")
                            .tag(seconds)
                    }
                }
                .disabled(!settings.enabled)

                Picker(
                    "持續監測時間",
                    selection: $settings.durationHours
                ) {
                    ForEach(
                        MonitoringSettings.allowedDurations,
                        id: \.self
                    ) { hours in

                        Text("\(hours) 小時")
                            .tag(hours)
                    }
                }
                .disabled(!settings.enabled)
            }

            Section("座位條件") {

                LabeledContent(
                    "購票張數",
                    value: "\(ticketCount) 張"
                )

                if ticketCount > 1 {

                    if seatPreference == "不連號亦可" {

                        Text("依目前座位偏好，不限制連號。")
                            .font(.caption)
                            .foregroundStyle(.secondary)

                    } else {

                        Toggle(
                            "要求連號座位",
                            isOn: $settings.requireAdjacentSeats
                        )
                        .disabled(!settings.enabled)
                    }

                } else {

                    Text("單人座位，不需要判斷連號。")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }

            Section("提醒方式") {

                Toggle(
                    "聲音提醒",
                    isOn: $settings.soundEnabled
                )
                .disabled(!settings.enabled)

                Toggle(
                    "系統通知",
                    isOn: $settings.notificationEnabled
                )
                .disabled(!settings.enabled)
            }

            Section("安全及停止條件") {

                safetyRow("發現符合條件的空位時停止監測")

                safetyRow("遇到網站流量限制時暫停")

                safetyRow("遇到驗證碼時暫停")

                safetyRow("確認購票完成後停止監測")
            }

            Section("監測資訊") {

                LabeledContent(
                    "預估排程檢查次數",
                    value: "\(estimatedChecks) 次"
                )

                Text("目前僅儲存監測設定，尚未連接實際票況查詢引擎。")
                    .font(.caption)
                    .foregroundStyle(.secondary)

                Text("iOS 背景執行受到系統限制，無法保證固定間隔持續查詢。")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
        .navigationTitle("定期刷票設定")
        .navigationBarTitleDisplayMode(.inline)
        .onAppear {

            settings.stopOnMatch = true
            settings.pauseOnRateLimit = true
            settings.pauseOnCaptcha = true
            settings.stopAfterPurchase = true
        }
    }

    private var estimatedChecks: Int {

        settings.enabled
            ? settings.estimatedCheckCount
            : 0
    }

    private func safetyRow(
        _ title: String
    ) -> some View {

        Label(
            title,
            systemImage: "checkmark.shield.fill"
        )
        .font(.subheadline)
        .foregroundStyle(.secondary)
    }
}
